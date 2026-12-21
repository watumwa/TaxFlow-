import json, sqlite3
from contextlib import closing
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.http import FileResponse, JsonResponse, HttpResponse
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_protect
from django.views.decorators.http import require_http_methods
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from ledger import connect, get_items, add_item, post, reports, operations, save_party, close_period, returnable, create_quote, update_delivery, shift_action, save_reconciliation
from report_exports import export_report
from psycopg import IntegrityError as PostgresIntegrityError
from decimal import Decimal

def run(fn,snapshot=False):
    try:
        with closing(connect()) as db:
            if snapshot:
                db.execute("BEGIN IMMEDIATE")
                try: return fn(db)
                finally: db.rollback()
            return fn(db)
    except (ValueError, TypeError, KeyError, sqlite3.IntegrityError, PostgresIntegrityError) as exc:
        raise ValidationError({"detail":str(exc)}) from exc

def payload(request):
    if not isinstance(request.data,dict): raise ValidationError({"detail":"Expected JSON object"})
    return request.data

@ensure_csrf_cookie
def home(request):
    path=settings.FRONTEND_DIST/"index.html"
    if not path.is_file(): return HttpResponse("Build the React frontend first: cd frontend && npm ci && npm run build.",status=503)
    return FileResponse(path.open("rb"),content_type="text/html")

@ensure_csrf_cookie
@require_http_methods(["GET"])
def session_status(request):
    return JsonResponse({"authenticated":request.user.is_authenticated,"username":request.user.get_username() if request.user.is_authenticated else ""})

@csrf_protect
@require_http_methods(["POST"])
def sign_in(request):
    try: data=json.loads(request.body)
    except (ValueError,TypeError): return JsonResponse({"detail":"Invalid request"},status=400)
    if not isinstance(data,dict): return JsonResponse({"detail":"Invalid request"},status=400)
    user=authenticate(request,username=data.get("username",""),password=data.get("password",""))
    if user is None: return JsonResponse({"detail":"Invalid username or password"},status=401)
    login(request,user);return JsonResponse({"authenticated":True,"username":user.get_username()})

@csrf_protect
@require_http_methods(["POST"])
def sign_out(request):
    logout(request);return JsonResponse({"authenticated":False})

@api_view(["GET","POST"])
def items(request):
    if request.method=="GET": return Response(run(get_items,snapshot=True))
    return Response(run(lambda db:{"id":add_item(db,payload(request))}),status=201)

@api_view(["POST"])
def transactions(request): return Response(run(lambda db:{"id":post(db,payload(request))}),status=201)

@api_view(["GET"])
def reports_view(request):
    start,end=request.query_params.get("start"),request.query_params.get("end")
    return Response(run(lambda db:reports(db,start,end),snapshot=True))

@api_view(["GET"])
def operations_view(request): return Response(run(operations,snapshot=True))

@api_view(["GET"])
def documents(request):
    return Response(run(lambda db:[dict(r,gross=float(r["gross"])) for r in db.execute("SELECT d.*,SUM(l.gross)/100.0 AS gross FROM documents d JOIN lines l ON l.doc=d.id GROUP BY d.id ORDER BY d.id DESC LIMIT 200")],snapshot=True))

@api_view(["GET"])
def return_lines(request,doc): return Response(run(lambda db:returnable(db,doc),snapshot=True))

def mutation(service,key,status=200):
    @api_view(["POST"])
    def view(request): return Response(run(lambda db:{key:service(db,payload(request))}),status=status)
    return view

parties=mutation(save_party,"id",201)
quotes=mutation(create_quote,"id",201)
deliveries=mutation(update_delivery,"success")
periods=mutation(close_period,"through_day")
shifts=mutation(shift_action,"id")
reconciliations=mutation(save_reconciliation,"id")

@api_view(["GET"])
def export_view(request):
    start,end,kind,fmt=(request.query_params.get(x) for x in ("start","end","kind","format"))
    output,mime,name=run(lambda db:export_report(reports(db,start,end),start,end,kind,fmt),snapshot=True)
    return FileResponse(output,as_attachment=True,filename=name,content_type=mime)
