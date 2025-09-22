"""
Utility functions for API Contract Crash-Tester
"""
import json
import csv
import os
from datetime import datetime, timedelta
from django.conf import settings
from django.template.loader import render_to_string
from .models import TestRun, TestResult, FlakyEndpoint
from core import models


def parse_openapi_spec(spec_data):
    """Parse OpenAPI specification and extract endpoints"""
    endpoints = []
    
    if 'paths' not in spec_data:
        return endpoints
    
    for path, path_data in spec_data['paths'].items():
        for method, method_data in path_data.items():
            if method.upper() in ['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'HEAD', 'OPTIONS']:
                endpoint = {
                    'method': method.upper(),
                    'path': path,
                    'description': method_data.get('summary', ''),
                    'auth_required': 'security' in method_data,
                    'expected_status_codes': []
                }
                
                # Extract expected status codes
                if 'responses' in method_data:
                    endpoint['expected_status_codes'] = [
                        int(code) for code in method_data['responses'].keys()
                        if code.isdigit()
                    ]
                
                # Extract response schema
                if 'responses' in method_data:
                    for status_code, response_data in method_data['responses'].items():
                        if status_code.startswith('2') and 'content' in response_data:
                            content = response_data['content']
                            if 'application/json' in content:
                                schema = content['application/json'].get('schema')
                                if schema:
                                    endpoint['schema'] = schema
                                    break
                
                endpoints.append(endpoint)
    
    return endpoints


def generate_report(spec, format_type='html', period='7d', **options):
    """Generate export report"""
    # Calculate date range
    if period == '24h':
        start_date = datetime.now() - timedelta(hours=24)
    elif period == '7d':
        start_date = datetime.now() - timedelta(days=7)
    elif period == '30d':
        start_date = datetime.now() - timedelta(days=30)
    elif period == '90d':
        start_date = datetime.now() - timedelta(days=90)
    else:
        start_date = datetime.now() - timedelta(days=7)
    
    # Get test runs in period
    test_runs = TestRun.objects.filter(
        spec=spec,
        status='completed',
        started_at__gte=start_date
    ).order_by('-started_at')
    
    # Get test results
    test_results = TestResult.objects.filter(
        test_run__in=test_runs
    ).select_related('endpoint', 'test_run')
    
    # Get flaky endpoints
    flaky_endpoints = FlakyEndpoint.objects.filter(
        endpoint__spec=spec,
        is_active=True
    ).select_related('endpoint')
    
    # Calculate statistics
    stats = calculate_report_stats(test_runs, test_results)
    
    # Prepare report data
    report_data = {
        'spec': spec,
        'period': period,
        'generated_at': datetime.now(),
        'stats': stats,
        'test_runs': test_runs,
        'flaky_endpoints': flaky_endpoints,
        'options': options
    }
    
    # Generate report based on format
    if format_type == 'html':
        return generate_html_report(report_data)
    elif format_type == 'json':
        return generate_json_report(report_data)
    elif format_type == 'csv':
        return generate_csv_report(report_data)
    else:
        raise ValueError(f"Unsupported format: {format_type}")


def calculate_report_stats(test_runs, test_results):
    """Calculate statistics for report"""
    if not test_runs.exists():
        return {
            'total_runs': 0,
            'success_rate': 0,
            'avg_response_time': 0,
            'total_endpoints': 0,
            'flaky_count': 0
        }
    
    total_runs = test_runs.count()
    total_endpoints = sum(run.total_endpoints for run in test_runs)
    total_passed = sum(run.passed for run in test_runs)
    
    success_rate = (total_passed / total_endpoints * 100) if total_endpoints > 0 else 0
    
    avg_response_time = test_results.aggregate(
        avg_time=models.Avg('response_time')
    )['avg_time'] or 0
    
    flaky_count = FlakyEndpoint.objects.filter(
        endpoint__spec=test_runs.first().spec,
        is_active=True
    ).count()
    
    return {
        'total_runs': total_runs,
        'success_rate': round(success_rate, 1),
        'avg_response_time': round(avg_response_time),
        'total_endpoints': total_endpoints,
        'flaky_count': flaky_count
    }


def generate_html_report(report_data):
    """Generate HTML report"""
    html_content = render_to_string('reports/html_report.html', report_data)
    
    # Save to file
    filename = f"report_{report_data['spec'].id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
    file_path = os.path.join(settings.MEDIA_ROOT, 'reports', filename)
    
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    
    with open(file_path, 'w', encoding='utf-8') as f:
        f.write(html_content)
    
    return file_path


def generate_json_report(report_data):
    """Generate JSON report"""
    # Convert data to JSON-serializable format
    json_data = {
        'spec': {
            'id': report_data['spec'].id,
            'name': report_data['spec'].name,
            'base_url': report_data['spec'].base_url,
        },
        'period': report_data['period'],
        'generated_at': report_data['generated_at'].isoformat(),
        'stats': report_data['stats'],
        'test_runs': [
            {
                'id': run.id,
                'started_at': run.started_at.isoformat(),
                'duration': run.duration,
                'passed': run.passed,
                'failed': run.failed,
                'warnings': run.warnings,
                'trigger': run.trigger
            }
            for run in report_data['test_runs']
        ],
        'flaky_endpoints': [
            {
                'endpoint': f"{flaky.endpoint.method} {flaky.endpoint.path}",
                'failure_rate': flaky.failure_rate,
                'failure_count': flaky.failure_count,
                'total_runs': flaky.total_runs,
                'last_failure': flaky.last_failure.isoformat() if flaky.last_failure else None
            }
            for flaky in report_data['flaky_endpoints']
        ]
    }
    
    # Save to file
    filename = f"report_{report_data['spec'].id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    file_path = os.path.join(settings.MEDIA_ROOT, 'reports', filename)
    
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    
    with open(file_path, 'w', encoding='utf-8') as f:
        json.dump(json_data, f, indent=2)
    
    return file_path


def generate_csv_report(report_data):
    """Generate CSV report"""
    filename = f"report_{report_data['spec'].id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    file_path = os.path.join(settings.MEDIA_ROOT, 'reports', filename)
    
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    
    with open(file_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        
        # Write header
        writer.writerow([
            'Test Run ID', 'Started At', 'Duration (s)', 'Total Endpoints',
            'Passed', 'Failed', 'Warnings', 'Success Rate (%)', 'Trigger'
        ])
        
        # Write test run data
        for run in report_data['test_runs']:
            success_rate = (run.passed / run.total_endpoints * 100) if run.total_endpoints > 0 else 0
            writer.writerow([
                run.id,
                run.started_at.strftime('%Y-%m-%d %H:%M:%S'),
                run.duration or 0,
                run.total_endpoints,
                run.passed,
                run.failed,
                run.warnings,
                round(success_rate, 1),
                run.trigger
            ])
    
    return file_path