import os 
from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'api_tester.settings')

app = Celery('api_tester')

app.config_from_object('django.conf:settings', namespace='CELERY')

app.autodiscover_tasks()

@app.task(bind = True)
def debug_task(self):
    print(f"Request: {self.request!r}")