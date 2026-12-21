"""Persistent login throttling and append-only application audit records."""
import hashlib
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from taxflow_core.models import LoginBucket,AuditEvent

def audit(user,action,outcome="success",target="",detail=None):
    authenticated=user is not None and user.is_authenticated
    return AuditEvent.objects.create(actor=user if authenticated else None,actor_name=user.get_username()[:150] if authenticated else "",action=action[:80],outcome=outcome,target=str(target)[:160],detail=detail or {})

def throttle_key(kind,value):
    return hashlib.sha256((kind+":"+value).encode()).hexdigest()

def reserve_login(username,ip):
    now=timezone.now(); cutoff=now-timedelta(minutes=15)
    # Account-wide and source-wide throttles; sorted order avoids deadlocks.
    checks=sorted([(throttle_key("account",username.casefold()),5),(throttle_key("source",ip),30)])
    with transaction.atomic():
        buckets=[]
        for key,limit in checks:
            LoginBucket.objects.get_or_create(key=key,defaults={"window_start":now})
            bucket=LoginBucket.objects.select_for_update().get(key=key)
            if bucket.window_start<=cutoff:bucket.window_start=now;bucket.attempts=0
            buckets.append((bucket,limit))
        if any(b.attempts>=limit for b,limit in buckets):return False
        for b,_ in buckets:
            # Atomic F expression also avoids lost updates in local SQLite.
            b.save(update_fields=["window_start","attempts","updated"])
            from django.db.models import F
            LoginBucket.objects.filter(pk=b.pk).update(attempts=F("attempts")+1)
    return True

def reset_account_throttle(username):
    LoginBucket.objects.filter(key=throttle_key("account",username.casefold())).delete()
