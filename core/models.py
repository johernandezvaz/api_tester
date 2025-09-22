from django.db import models
from django.contrib.auth.models import User
import json


class APISpec(models.Model):
    """Stores uploaded OpenAPI/Swagger specifications"""
    name = models.CharField(max_length=255)
    file_path = models.FileField(upload_to='specs/')
    spec_data = models.JSONField()
    base_url = models.URLField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return self.name


class Endpoint(models.Model):
    """Individual API endpoints to test"""
    HTTP_METHODS = [
        ('GET', 'GET'),
        ('POST', 'POST'),
        ('PUT', 'PUT'),
        ('DELETE', 'DELETE'),
        ('PATCH', 'PATCH'),
        ('HEAD', 'HEAD'),
        ('OPTIONS', 'OPTIONS'),
    ]
    
    spec = models.ForeignKey(APISpec, on_delete=models.CASCADE, related_name='endpoints')
    method = models.CharField(max_length=10, choices=HTTP_METHODS)
    path = models.CharField(max_length=500)
    description = models.TextField(blank=True)
    schema = models.JSONField(null=True, blank=True)
    auth_required = models.BooleanField(default=False)
    expected_status_codes = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        unique_together = ['spec', 'method', 'path']
    
    def __str__(self):
        return f"{self.method} {self.path}"


class TestConfiguration(models.Model):
    """Test configuration settings"""
    spec = models.OneToOneField(APISpec, on_delete=models.CASCADE, related_name='config')
    
    # General settings
    timeout = models.IntegerField(default=5000)  # milliseconds
    retry_attempts = models.IntegerField(default=3)
    
    # Authentication
    auth_type = models.CharField(max_length=20, default='none')
    auth_token = models.TextField(blank=True)
    api_key = models.CharField(max_length=255, blank=True)
    
    # Schema validation
    enable_schema_validation = models.BooleanField(default=True)
    strict_mode = models.BooleanField(default=True)
    validate_response_headers = models.BooleanField(default=True)
    
    # Performance testing
    enable_latency_checks = models.BooleanField(default=True)
    max_response_time = models.IntegerField(default=2000)  # milliseconds
    enable_load_testing = models.BooleanField(default=False)
    concurrent_requests = models.IntegerField(default=5)
    
    # Error handling
    expect_error_codes = models.BooleanField(default=True)
    allowed_error_codes = models.JSONField(default=list)
    flag_unexpected_errors = models.BooleanField(default=True)
    
    # Reporting
    enable_detailed_logs = models.BooleanField(default=True)
    save_responses = models.BooleanField(default=False)
    enable_notifications = models.BooleanField(default=False)
    notification_webhook = models.URLField(blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class TestRun(models.Model):
    """Test execution runs"""
    TRIGGER_CHOICES = [
        ('manual', 'Manual'),
        ('scheduled', 'Scheduled'),
        ('webhook', 'Webhook'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('running', 'Running'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
    ]
    
    spec = models.ForeignKey(APISpec, on_delete=models.CASCADE, related_name='test_runs')
    trigger = models.CharField(max_length=20, choices=TRIGGER_CHOICES, default='manual')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    
    # Results summary
    total_endpoints = models.IntegerField(default=0)
    passed = models.IntegerField(default=0)
    failed = models.IntegerField(default=0)
    warnings = models.IntegerField(default=0)
    
    # Timing
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    duration = models.IntegerField(null=True, blank=True)  # seconds
    
    # Additional data
    error_message = models.TextField(blank=True)
    
    def __str__(self):
        return f"Test Run {self.id} - {self.spec.name}"


class TestResult(models.Model):
    """Individual test results for each endpoint"""
    STATUS_CHOICES = [
        ('passed', 'Passed'),
        ('failed', 'Failed'),
        ('warning', 'Warning'),
        ('skipped', 'Skipped'),
    ]
    
    test_run = models.ForeignKey(TestRun, on_delete=models.CASCADE, related_name='results')
    endpoint = models.ForeignKey(Endpoint, on_delete=models.CASCADE)
    
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    response_time = models.IntegerField()  # milliseconds
    status_code = models.IntegerField()
    
    # Test details
    schema_valid = models.BooleanField(default=True)
    auth_passed = models.BooleanField(default=True)
    latency_acceptable = models.BooleanField(default=True)
    
    # Response data
    response_headers = models.JSONField(default=dict)
    response_body = models.TextField(blank=True)
    
    # Error information
    error_message = models.TextField(blank=True)
    error_details = models.JSONField(default=dict)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.endpoint} - {self.status}"


class FlakyEndpoint(models.Model):
    """Tracks endpoints with intermittent failures"""
    endpoint = models.OneToOneField(Endpoint, on_delete=models.CASCADE, related_name='flaky_data')
    failure_count = models.IntegerField(default=0)
    total_runs = models.IntegerField(default=0)
    failure_rate = models.FloatField(default=0.0)
    last_failure = models.DateTimeField(null=True, blank=True)
    failure_pattern = models.TextField(blank=True)
    
    # Thresholds
    min_runs_threshold = models.IntegerField(default=10)
    failure_rate_threshold = models.FloatField(default=0.1)  # 10%
    
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def update_stats(self):
        """Update failure statistics"""
        if self.total_runs > 0:
            self.failure_rate = self.failure_count / self.total_runs
        self.save()
    
    def is_flaky(self):
        """Determine if endpoint should be flagged as flaky"""
        return (
            self.total_runs >= self.min_runs_threshold and
            self.failure_rate >= self.failure_rate_threshold
        )
    
    def __str__(self):
        return f"Flaky: {self.endpoint} ({self.failure_rate:.1%})"


class ExportReport(models.Model):
    """Generated export reports"""
    FORMAT_CHOICES = [
        ('html', 'HTML'),
        ('json', 'JSON'),
        ('csv', 'CSV'),
    ]
    
    spec = models.ForeignKey(APISpec, on_delete=models.CASCADE, related_name='reports')
    format = models.CharField(max_length=10, choices=FORMAT_CHOICES)
    file_path = models.FileField(upload_to='reports/')
    
    # Report parameters
    period = models.CharField(max_length=20, default='7d')
    include_details = models.BooleanField(default=True)
    include_charts = models.BooleanField(default=True)
    include_raw_data = models.BooleanField(default=False)
    
    # Metadata
    file_size = models.IntegerField(default=0)  # bytes
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.spec.name} - {self.format.upper()} Report"