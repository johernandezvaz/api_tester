"""
Celery tasks for background processing
"""
import requests
import time
import json
from datetime import datetime
from celery import shared_task
from django.utils import timezone
from jsonschema import validate, ValidationError
from .models import TestRun, TestResult, Endpoint, FlakyEndpoint


@shared_task
def run_api_tests(test_run_id):
    """Execute API tests for all endpoints in a test run"""
    try:
        test_run = TestRun.objects.get(id=test_run_id)
        test_run.status = 'running'
        test_run.save()
        
        spec = test_run.spec
        config = spec.config
        endpoints = spec.endpoints.all()
        
        passed = 0
        failed = 0
        warnings = 0
        
        start_time = time.time()
        
        for endpoint in endpoints:
            try:
                result = test_endpoint(endpoint, config)
                
                # Create test result
                TestResult.objects.create(
                    test_run=test_run,
                    endpoint=endpoint,
                    **result
                )
                
                # Update counters
                if result['status'] == 'passed':
                    passed += 1
                elif result['status'] == 'failed':
                    failed += 1
                else:
                    warnings += 1
                
                # Update flaky endpoint tracking
                update_flaky_endpoint_stats(endpoint, result['status'] == 'failed')
                
            except Exception as e:
                # Create failed result for endpoint
                TestResult.objects.create(
                    test_run=test_run,
                    endpoint=endpoint,
                    status='failed',
                    response_time=0,
                    status_code=0,
                    error_message=str(e)
                )
                failed += 1
        
        # Update test run
        end_time = time.time()
        test_run.status = 'completed'
        test_run.completed_at = timezone.now()
        test_run.duration = int(end_time - start_time)
        test_run.passed = passed
        test_run.failed = failed
        test_run.warnings = warnings
        test_run.save()
        
    except TestRun.DoesNotExist:
        pass
    except Exception as e:
        try:
            test_run.status = 'failed'
            test_run.error_message = str(e)
            test_run.completed_at = timezone.now()
            test_run.save()
        except:
            pass


def test_endpoint(endpoint, config):
    """Test a single endpoint"""
    url = f"{endpoint.spec.base_url.rstrip('/')}{endpoint.path}"
    
    # Prepare headers
    headers = {'Content-Type': 'application/json'}
    
    # Add authentication
    if config.auth_type == 'bearer' and config.auth_token:
        headers['Authorization'] = f'Bearer {config.auth_token}'
    elif config.auth_type == 'apikey' and config.api_key:
        headers['X-API-Key'] = config.api_key
    
    # Prepare request parameters
    request_params = {
        'timeout': config.timeout / 1000,  # Convert to seconds
        'headers': headers
    }
    
    # Add sample data for POST/PUT requests
    if endpoint.method in ['POST', 'PUT', 'PATCH']:
        request_params['json'] = {'test': 'data'}
    
    start_time = time.time()
    
    try:
        # Make request with retries
        response = None
        last_error = None
        
        for attempt in range(config.retry_attempts + 1):
            try:
                response = requests.request(
                    method=endpoint.method,
                    url=url,
                    **request_params
                )
                break
            except requests.RequestException as e:
                last_error = e
                if attempt < config.retry_attempts:
                    time.sleep(1)  # Wait before retry
                continue
        
        if response is None:
            raise last_error
        
        end_time = time.time()
        response_time = int((end_time - start_time) * 1000)  # Convert to milliseconds
        
        # Analyze response
        result = {
            'status': 'passed',
            'response_time': response_time,
            'status_code': response.status_code,
            'response_headers': dict(response.headers),
            'response_body': response.text[:1000] if config.save_responses else '',
            'schema_valid': True,
            'auth_passed': True,
            'latency_acceptable': True,
            'error_message': '',
            'error_details': {}
        }
        
        # Check status code
        expected_codes = endpoint.expected_status_codes or [200, 201, 204]
        if response.status_code not in expected_codes:
            if config.expect_error_codes and response.status_code in config.allowed_error_codes:
                result['status'] = 'warning'
                result['error_message'] = f'Unexpected status code: {response.status_code}'
            else:
                result['status'] = 'failed'
                result['error_message'] = f'Unexpected status code: {response.status_code}'
        
        # Check response time
        if config.enable_latency_checks and response_time > config.max_response_time:
            result['latency_acceptable'] = False
            if result['status'] == 'passed':
                result['status'] = 'warning'
            result['error_message'] += f' Slow response: {response_time}ms'
        
        # Schema validation
        if config.enable_schema_validation and endpoint.schema:
            try:
                response_data = response.json()
                validate(instance=response_data, schema=endpoint.schema)
            except (ValidationError, json.JSONDecodeError) as e:
                result['schema_valid'] = False
                result['status'] = 'failed'
                result['error_message'] += f' Schema validation failed: {str(e)}'
        
        # Header validation
        if config.validate_response_headers:
            content_type = response.headers.get('Content-Type', '')
            if 'application/json' not in content_type and endpoint.method != 'DELETE':
                result['status'] = 'warning'
                result['error_message'] += f' Unexpected Content-Type: {content_type}'
        
        return result
        
    except Exception as e:
        end_time = time.time()
        response_time = int((end_time - start_time) * 1000)
        
        return {
            'status': 'failed',
            'response_time': response_time,
            'status_code': 0,
            'response_headers': {},
            'response_body': '',
            'schema_valid': False,
            'auth_passed': False,
            'latency_acceptable': False,
            'error_message': str(e),
            'error_details': {'exception': type(e).__name__}
        }


def update_flaky_endpoint_stats(endpoint, failed):
    """Update flaky endpoint statistics"""
    flaky, created = FlakyEndpoint.objects.get_or_create(
        endpoint=endpoint,
        defaults={
            'failure_count': 1 if failed else 0,
            'total_runs': 1,
            'last_failure': timezone.now() if failed else None
        }
    )
    
    if not created:
        flaky.total_runs += 1
        if failed:
            flaky.failure_count += 1
            flaky.last_failure = timezone.now()
        
        flaky.update_stats()
        
        # Activate/deactivate based on flaky status
        flaky.is_active = flaky.is_flaky()
        flaky.save()