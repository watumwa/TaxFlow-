from django.db import models
from django.conf import settings

class LoginBucket(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    window_start = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    updated = models.DateTimeField(auto_now=True)

class AuditEvent(models.Model):
    created = models.DateTimeField(auto_now_add=True, db_index=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.SET_NULL,related_name="taxflow_audit_events")
    actor_name = models.CharField(max_length=150,blank=True)
    action = models.CharField(max_length=80)
    outcome = models.CharField(max_length=16)
    target = models.CharField(max_length=160,blank=True)
    detail = models.JSONField(default=dict)
    class Meta:
        ordering = ("-id",)
        indexes = [models.Index(fields=["action","created"])]
