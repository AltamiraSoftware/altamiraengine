"""Conservative quota guard for one local installation (including CLI processes).

This is not Google's authoritative quota counter. Only explicit read requests
may be retried; uncertain writes and OpenRouter calls are never replayed.
"""
import json
import time
import threading
from altamira.core import file_lock
import os
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

class ApiError(Exception):
    def __init__(self,status,reason,message):
        super().__init__(message)
        self.status=status
        self.reason=reason

def classify(status, message):
    text=message.lower()
    if 'invalid_grant' in text:return 'oauth_reauthorize'
    if 'cloud_project_not_approved_for_production' in text:return 'ads_test_only'
    if 'developer_token_not_approved' in text:return 'ads_access_restricted'
    if 'access_token_scope_insufficient' in text or 'insufficient authentication scopes' in text:return 'scope_missing'
    if 'service_disabled' in text or 'has not been used in project' in text:return 'api_disabled'
    if status==429 or any(x in text for x in ('quota','resource_exhausted','ratelimit','rate limit')):return 'quota'
    if status==401:return 'oauth_reauthorize'
    if status==403:return 'permission_denied'
    if status==404:return 'resource_not_found'
    if status>=500:return 'upstream_unavailable'
    return 'request_invalid'

def service(url):
    host=urlsplit(url).hostname
    if host=='tagmanager.googleapis.com':return 'gtm'
    if host=='searchconsole.googleapis.com' and urlsplit(url).path.endswith('/urlInspection/index:inspect'):return 'url_inspection'
    if host=='googleads.googleapis.com' and urlsplit(url).path.endswith(':generateKeywordIdeas'):return 'keyword_planner'
    return None

def is_read(url,data,method=None):
    u=urlsplit(url)
    if method and method.upper() not in ('GET','POST'):return False
    if method=='POST' and data is None:return False
    return (u.hostname in ('googleads.googleapis.com','analyticsadmin.googleapis.com','analyticsdata.googleapis.com','tagmanager.googleapis.com','searchconsole.googleapis.com') and
            (data is None or u.path.endswith((':searchStream',':search',':generateKeywordIdeas',':runReport','/searchAnalytics/query','/urlInspection/index:inspect'))))

# 24/100s with a margin for clock drift; local one-project budget.
LIMITS={'gtm':(24,100,10000),'keyword_planner':(1,1.1,None),'url_inspection':(10,60,500)}
_lock=threading.Lock()

def reserve(root, name, *, clock=time.time, sleep=time.sleep):
    if name not in LIMITS:return
    count,window,daily=LIMITS[name]
    folder=Path(root)/'data';folder.mkdir(exist_ok=True,mode=0o700)
    path=folder/'api-quota.json'
    while True:
        with _lock,(folder/'api-quota.lock').open('a') as lock:
            os.chmod(lock.name,0o600);file_lock.acquire(lock)
            try:
                try:
                    state=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
                except (OSError,ValueError):state={}
                now=clock()
                events=[x for x in state.get(name,[]) if isinstance(x,(int,float)) and now-86400 < x <= now]
                recent=[x for x in events if now-window<x]
                if daily and len(events)>=daily:raise ApiError(429,'quota','Cuota local diaria agotada; espera antes de reintentar.')
                if len(recent)<count:
                    state[name]=events+[now]
                    tmp=path.with_suffix('.tmp')
                    tmp.write_text(json.dumps(state),encoding='utf-8');os.chmod(tmp,0o600);tmp.replace(path)
                    return
                delay=max(.05, min(recent)+window-now)
            finally:file_lock.release(lock)
        # No holding the lock during the wait, including across processes.
        sleep(delay)
