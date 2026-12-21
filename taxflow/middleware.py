from django.conf import settings

class SecurityHeaders:
    def __init__(self,get_response):self.get_response=get_response
    def __call__(self,request):
        response=self.get_response(request)
        response["Permissions-Policy"]="camera=(), microphone=(), geolocation=()"
        response["X-Content-Type-Options"]="nosniff"
        if not settings.DEBUG:
            response["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        if request.path.startswith("/api/") or request.path=="/":
            response["Cache-Control"]="no-store"
        return response
