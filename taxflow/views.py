import json, sqlite3
from contextlib import closing
from django.conf import settings
from django.contrib.auth import authenticate, login, logout, get_user_model, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction, connection, IntegrityError
from django.http import FileResponse, JsonResponse, HttpResponse
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_protect
from django.views.decorators.http import require_http_methods
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError, PermissionDenied, NotFound
from ledger import record_fiscal_reference, connect, get_items, add_item, post, reports, operations, save_party, close_period, returnable, create_quote, update_delivery, shift_action, save_reconciliation
from report_exports import export_report
from psycopg import IntegrityError as PostgresIntegrityError
from .access import ROLE_LABELS, ROLE_PERMISSIONS, permissions, require, role_of, assigned_role, set_role, session_data, readable_kinds
from .security import audit, reserve_login, reset_account_throttle
from taxflow_core.models import AuditEvent

def run(fn,snapshot=False):
    try:
        with closing(connect()) as db:
            if snapshot:
                db.execute("BEGIN IMMEDIATE")
                try:return fn(db)
                finally:db.rollback()
            return fn(db)
    except (ValueError,TypeError,KeyError,AttributeError) as exc:
        raise ValidationError({"detail":str(exc)}) from exc
    except (sqlite3.IntegrityError,PostgresIntegrityError) as exc:
        raise ValidationError({"detail":"The record conflicts with existing data or a database constraint."}) from exc

def payload(request):
    if not isinstance(request.data,dict):raise ValidationError({"detail":"Expected JSON object"})
    return {k:v for k,v in request.data.items() if not k.startswith("_")}

def guard(request,*options):
    try:return require(request.user,*options)
    except PermissionDenied:
        audit(request.user,"access.denied","denied",request.path,{"required":list(options)})
        raise

def posted(request,action,target,detail=None):
    audit(request.user,action,target=target,detail=detail)

@ensure_csrf_cookie
def home(request):
    path=settings.FRONTEND_DIST/"index.html"
    if not path.is_file():return HttpResponse("Build the React frontend first: cd frontend && npm ci && npm run build.",status=503)
    return FileResponse(path.open("rb"),content_type="text/html")

@ensure_csrf_cookie
@require_http_methods(["GET"])
def session_status(request):return JsonResponse(session_data(request.user))

@csrf_protect
@require_http_methods(["POST"])
def sign_in(request):
    try:data=json.loads(request.body)
    except (ValueError,TypeError):return JsonResponse({"detail":"Invalid request"},status=400)
    if not isinstance(data,dict):return JsonResponse({"detail":"Invalid request"},status=400)
    username=data.get("username","");password=data.get("password","")
    if not isinstance(username,str) or not isinstance(password,str) or len(username)>150 or len(password)>1024:
        return JsonResponse({"detail":"Invalid username or password"},status=401)
    # REMOTE_ADDR is provided by the server; never trust arbitrary forwarded headers.
    source=request.META.get("REMOTE_ADDR","unknown")
    if not reserve_login(username,source):
        audit(None,"login.throttled","denied",username)
        response=JsonResponse({"detail":"Too many sign-in attempts. Try again in 15 minutes."},status=429)
        response["Retry-After"]="900";return response
    user=authenticate(request,username=username,password=password)
    if user is None:
        audit(None,"login.failed","denied",username)
        return JsonResponse({"detail":"Invalid username or password"},status=401)
    if role_of(user) is None:
        audit(user,"login.unassigned","denied",username)
        return JsonResponse({"detail":"Account has no assigned TaxFlow role. Contact your administrator."},status=403)
    reset_account_throttle(username)
    login(request,user)
    audit(user,"login.success",target=username)
    return JsonResponse(session_data(user))

@csrf_protect
@require_http_methods(["POST"])
def sign_out(request):
    if request.user.is_authenticated:audit(request.user,"logout",target=request.user.get_username())
    logout(request);return JsonResponse(session_data(request.user))

def catalog_for(db,perms):
    result=get_items(db)
    if "catalog.cost" not in perms:
        for item in result:
            for field in ("wac","stock_value","value"):item.pop(field,None)
    return result

@api_view(["GET","POST"])
def items(request):
    if request.method=="GET":
        p=guard(request,"catalog.read")
        return Response(run(lambda db:catalog_for(db,p),snapshot=True))
    guard(request,"catalog.write")
    result=run(lambda db:{"id":add_item(db,payload(request))})
    posted(request,"catalog.created",result["id"])
    return Response(result,status=201)

@api_view(["POST"])
def transactions(request):
    data=payload(request);kind=data.get("kind","")
    p=guard(request,"post."+str(kind))
    if kind=="wastage" and not str(data.get("reason","")).strip():raise ValidationError({"detail":"Record the reason for stock write-off."})
    data.update(_actor_id=request.user.pk,_actor_name=request.user.get_username(),_restrict_pricing="pricing.override" not in p)
    doc=run(lambda db:post(db,data))
    posted(request,"transaction.posted",f"TF-{doc}",{"kind":kind})
    return Response({"id":doc},status=201)

def validate_range(request):return request.query_params.get("start"),request.query_params.get("end")
@api_view(["GET"])
def reports_view(request):
    guard(request,"finance.read","dashboard.read")
    start,end=validate_range(request)
    return Response(run(lambda db:reports(db,start,end),snapshot=True))

def tax_only(report,full=False):
    result={k:report[k] for k in ("output_vat","input_vat","vat_net","vat_balance","vat_payments","missing_fdn","tax_rows")}
    if not full:
        clean=[]
        for row in result["tax_rows"]:
            r={k:v for k,v in row.items() if k not in ("cost","base_qty")}
            r["journal"]=[j for j in row["journal"] if j["account"] in ("Input VAT","Output VAT")]
            clean.append(r)
        result["tax_rows"]=clean
    return result

@api_view(["GET"])
def tax_view(request):
    p=guard(request,"tax.read")
    start,end=validate_range(request)
    return Response(run(lambda db:tax_only(reports(db,start,end),"finance.read" in p),snapshot=True))

def operations_for(db,p,username):
    data=operations(db)
    data["parties"]=[x for x in data["parties"] if x["role"]+".read" in p]
    for k,perm in {"quotes":"quote.read","deliveries":"delivery.read","locks":"period.read","shifts":"shift.read","reconciliations":"reconcile.read"}.items():
        if perm not in p:data[k]=[]
    if "finance.read" not in p and "shift.read" in p:data["shifts"]=[s for s in data["shifts"] if s["operator"]==username]
    return data

@api_view(["GET"])
def operations_view(request):
    p=guard(request,"customer.read","supplier.read","quote.read","delivery.read","period.read","shift.read","reconcile.read")
    return Response(run(lambda db:operations_for(db,p,request.user.get_username()),snapshot=True))

@api_view(["GET"])
def documents(request):
    p=guard(request,"sales.read","purchases.read","inventory.read","finance.read")
    kinds=sorted(readable_kinds(p))
    def read(db):
        query="SELECT d.*,SUM(l.gross)/100.0 AS gross FROM documents d JOIN lines l ON l.doc=d.id WHERE d.kind IN ("+",".join("?" for _ in kinds)+") GROUP BY d.id ORDER BY d.id DESC LIMIT 200"
        rows=[dict(r,gross=float(r["gross"])) for r in db.execute(query,kinds)]
        for r in rows:r.pop("request_id",None)
        return rows
    return Response(run(read,snapshot=True))

@api_view(["POST"])
def fiscal_reference(request,doc):
    guard(request,"fiscal.write")
    data=payload(request)
    value=run(lambda db:record_fiscal_reference(db,doc,data.get("fdn"),data.get("reason")))
    posted(request,"fiscal.reference.recorded",f"TF-{doc}",value)
    return Response({"fdn":value["new"],"status":"manually_recorded"})

@api_view(["GET"])
def return_lines(request,doc):
    p=guard(request,"post.sale_return","post.purchase_return")
    def read(db):
        original=db.execute("SELECT kind FROM documents WHERE id=?",(doc,)).fetchone()
        if not original or f"post.{original['kind']}_return" not in p:raise NotFound("Returnable document not found")
        return returnable(db,doc)
    return Response(run(read,snapshot=True))

def mutation(service,key,perm,action,status=200):
    @api_view(["POST"])
    def view(request):
        p=guard(request,perm);data=payload(request)
        if action=="quote.created":data["_restrict_pricing"]="pricing.override" not in p
        if action=="shift.updated":
            data["operator"]=request.user.get_username()
            if "finance.read" not in p:data["_own_shift_only"]=True
        value=run(lambda db:service(db,data))
        posted(request,action,value)
        return Response({key:value},status=status)
    return view

@api_view(["POST"])
def parties(request):
    data=payload(request);role=data.get("role","")
    guard(request,str(role)+".write" if role in ("customer","supplier") else "invalid")
    value=run(lambda db:save_party(db,data))
    posted(request,"party.saved",value,{"role":role})
    return Response({"id":value},status=201)
quotes=mutation(create_quote,"id","quote.write","quote.created",201)
deliveries=mutation(update_delivery,"success","delivery.write","delivery.updated")
periods=mutation(close_period,"through_day","period.write","period.closed")
shifts=mutation(shift_action,"id","shift.write","shift.updated")
reconciliations=mutation(save_reconciliation,"id","reconcile.write","reconciliation.created")

@api_view(["GET"])
def export_view(request):
    start,end,kind,fmt=(request.query_params.get(x) for x in ("start","end","kind","format"))
    p=guard(request,"tax.read" if kind=="tax" else "finance.read")
    def read(db):
        r=reports(db,start,end)
        if kind=="tax":r=tax_only(r,"finance.read" in p)
        return export_report(r,start,end,kind,fmt)
    output,mime,name=run(read,snapshot=True)
    posted(request,"report.exported",kind,{"format":fmt,"start":start,"end":end})
    return FileResponse(output,as_attachment=True,filename=name,content_type=mime)

def user_record(user):
    role=assigned_role(user)
    return {"id":user.pk,"username":user.get_username(),"name":user.get_full_name(),"email":user.email,"role":role or "","role_label":ROLE_LABELS.get(role,"Unassigned"),"active":user.is_active,"superuser":user.is_superuser,"last_login":user.last_login}

def role_assignment_allowed(actor,role):
    if not isinstance(role,str) or role not in ROLE_PERMISSIONS:raise ValidationError({"detail":"Choose a valid role."})
    if role=="administrator" and not actor.is_superuser:raise PermissionDenied("Only the initial superuser may appoint another administrator.")

def check_password(value,user):
    if not isinstance(value,str) or len(value)>1024:raise ValidationError({"detail":"Invalid password."})
    try:validate_password(value,user)
    except DjangoValidationError as e:raise ValidationError({"detail":e.messages}) from e

@api_view(["GET","POST"])
def users(request):
    guard(request,"users.manage")
    User=get_user_model()
    if request.method=="GET":
        return Response({"users":[user_record(u) for u in User.objects.order_by("username").prefetch_related("groups")],"roles":[{"id":r,"label":v} for r,v in ROLE_LABELS.items() if r!="administrator" or request.user.is_superuser]})
    data=payload(request);role=data.get("role")
    role_assignment_allowed(request.user,role)
    username=str(data.get("username","")).strip()
    if not username or len(username)>150:raise ValidationError({"detail":"Enter a valid username."})
    try:UnicodeUsernameValidator()(username)
    except DjangoValidationError as e:raise ValidationError({"detail":e.messages}) from e
    try:
        with transaction.atomic():
            user=User(username=username,first_name=str(data.get("first_name",""))[:150],last_name=str(data.get("last_name",""))[:150],email=str(data.get("email",""))[:254])
            check_password(data.get("password"),user)
            user.set_password(data["password"]);user.save();set_role(user,role)
            posted(request,"user.created",username,{"role":role})
    except IntegrityError as e:raise ValidationError({"detail":"Username already exists."}) from e
    return Response(user_record(user),status=201)

@api_view(["POST"])
def update_user(request,user_id):
    guard(request,"users.manage")
    data=payload(request);User=get_user_model()
    with transaction.atomic():
        user=User.objects.select_for_update().filter(pk=user_id).first()
        if not user:raise NotFound("User not found")
        if user.pk==request.user.pk or user.is_superuser or (assigned_role(user)=="administrator" and not request.user.is_superuser):
            raise PermissionDenied("This protected account cannot be changed here.")
        role=data.get("role",assigned_role(user));role_assignment_allowed(request.user,role)
        active=data.get("active",user.is_active)
        if not isinstance(active,bool):raise ValidationError({"detail":"Invalid active status"})
        if data.get("password"):check_password(data["password"],user);user.set_password(data["password"])
        user.is_active=active
        user.save();set_role(user,role)
        posted(request,"user.updated",user.get_username(),{"role":role,"active":active,"password_reset":bool(data.get("password"))})
    return Response(user_record(user))

@api_view(["POST"])
def change_password(request):
    data=payload(request);user=request.user
    if not reserve_login(user.get_username(),request.META.get("REMOTE_ADDR","unknown")):raise PermissionDenied("Too many attempts. Try again later.")
    if not user.check_password(str(data.get("current_password",""))):
        audit(user,"password.failed","denied",user.get_username())
        raise ValidationError({"detail":"Current password is incorrect."})
    check_password(data.get("new_password"),user)
    user.set_password(data["new_password"]);user.save(update_fields=["password"])
    reset_account_throttle(user.get_username());update_session_auth_hash(request,user);posted(request,"password.changed",user.get_username())
    return Response({"success":True})

@api_view(["GET"])
def audit_events(request):
    guard(request,"audit.read")
    events=AuditEvent.objects.all()[:200]
    return Response([{"id":e.pk,"created":e.created,"actor":e.actor_name,"action":e.action,"outcome":e.outcome,"target":e.target,"detail":e.detail} for e in events])

@require_http_methods(["GET"])
def live(request):return JsonResponse({"status":"ok"})

@require_http_methods(["GET"])
def ready(request):
    try:
        with connection.cursor() as cursor:cursor.execute("SELECT 1");cursor.fetchone()
        AuditEvent.objects.exists()
        with closing(connect(initialize=False)) as db:db.execute("SELECT actor_id FROM documents LIMIT 1").fetchone()
    except Exception:
        return JsonResponse({"status":"unavailable"},status=503)
    return JsonResponse({"status":"ready"})
