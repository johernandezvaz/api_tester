"""
Views for API Contract Crash-Tester
"""
import json
import yaml
import os
from datetime import datetime, timedelta
from django.shortcuts import get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.conf import settings
from rest_framework import status, viewsets
from rest_framework.decorators import api_view, action
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser
from openapi_spec_validator import validate_spec
from .models import (
    APISpec, Endpoint, TestConfiguration, TestRun, 
    TestResult, FlakyEndpoint, ExportReport
)
from .serializers import (
    APISpecSerializer, EndpointSerializer, TestConfigurationSerializer,
    TestRunSerializer, TestRunSummarySerializer, TestResultSerializer,
    FlakyEndpointSerializer, ExportReportSerializer,
    SpecUploadSerializer, ManualSpecSerializer
)
from .tasks import run_api_tests
from .utils import parse_openapi_spec, generate_report
from core import models


class APISpecViewSet(viewsets.ModelViewSet):
    queryset = APISpec.objects.all()
    serializer_class = APISpecSerializer
    
    @action(detail=False, methods=['post'], parser_classes=[MultiPartParser, FormParser])
    def upload_spec(self, request):
        """Upload and parse OpenAPI/Swagger specification"""
        serializer = SpecUploadSerializer(data=request.data)
        if serializer.is_valid():
            try:
                uploaded_file = serializer.validated_data['file']
                name = serializer.validated_data['name']
                base_url = serializer.validated_data['base_url']
                
                # Read and parse the file
                file_content = uploaded_file.read().decode('utf-8')
                
                if uploaded_file.name.endswith(('.yaml', '.yml')):
                    spec_data = yaml.safe_load(file_content)
                else:
                    spec_data = json.loads(file_content)
                
                # Validate OpenAPI spec
                validate_spec(spec_data)
                
                # Create APISpec instance
                api_spec = APISpec.objects.create(
                    name=name,
                    spec_data=spec_data,
                    base_url=base_url
                )
                
                # Save the uploaded file
                api_spec.file_path.save(uploaded_file.name, uploaded_file)
                
                # Parse and create endpoints
                endpoints = parse_openapi_spec(spec_data)
                for endpoint_data in endpoints:
                    Endpoint.objects.create(
                        spec=api_spec,
                        **endpoint_data
                    )
                
                # Create default test configuration
                TestConfiguration.objects.create(
                    spec=api_spec,
                    allowed_error_codes=[400, 401, 403, 404, 422]
                )
                
                return Response({
                    'message': 'Spec uploaded successfully',
                    'spec_id': api_spec.id,
                    'endpoints_count': api_spec.endpoints.count()
                }, status=status.HTTP_201_CREATED)
                
            except Exception as e:
                return Response({
                    'error': f'Failed to process spec: {str(e)}'
                }, status=status.HTTP_400_BAD_REQUEST)
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=False, methods=['post'])
    def create_manual(self, request):
        """Create spec with manually defined endpoints"""
        serializer = ManualSpecSerializer(data=request.data)
        if serializer.is_valid():
            try:
                name = serializer.validated_data['name']
                base_url = serializer.validated_data['base_url']
                endpoints_data = serializer.validated_data['endpoints']
                
                # Create APISpec instance
                api_spec = APISpec.objects.create(
                    name=name,
                    base_url=base_url,
                    spec_data={'manual': True, 'endpoints': endpoints_data}
                )
                
                # Create endpoints
                for endpoint_data in endpoints_data:
                    Endpoint.objects.create(
                        spec=api_spec,
                        method=endpoint_data['method'],
                        path=endpoint_data['path'],
                        description=endpoint_data.get('description', ''),
                        expected_status_codes=[200, 201, 204]
                    )
                
                # Create default test configuration
                TestConfiguration.objects.create(
                    spec=api_spec,
                    allowed_error_codes=[400, 401, 403, 404, 422]
                )
                
                return Response({
                    'message': 'Manual spec created successfully',
                    'spec_id': api_spec.id,
                    'endpoints_count': api_spec.endpoints.count()
                }, status=status.HTTP_201_CREATED)
                
            except Exception as e:
                return Response({
                    'error': f'Failed to create manual spec: {str(e)}'
                }, status=status.HTTP_400_BAD_REQUEST)
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class TestRunViewSet(viewsets.ModelViewSet):
    queryset = TestRun.objects.all().order_by('-started_at')
    serializer_class = TestRunSerializer
    
    def get_serializer_class(self):
        if self.action == 'list':
            return TestRunSummarySerializer
        return TestRunSerializer
    
    @action(detail=False, methods=['post'])
    def start_test(self, request):
        """Start a new test run"""
        spec_id = request.data.get('spec_id')
        if not spec_id:
            return Response({
                'error': 'spec_id is required'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        try:
            spec = APISpec.objects.get(id=spec_id)
            
            # Create test run
            test_run = TestRun.objects.create(
                spec=spec,
                trigger='manual',
                status='pending',
                total_endpoints=spec.endpoints.count()
            )
            
            # Start background task
            run_api_tests.delay(test_run.id)
            
            return Response({
                'message': 'Test run started',
                'test_run_id': test_run.id
            }, status=status.HTTP_201_CREATED)
            
        except APISpec.DoesNotExist:
            return Response({
                'error': 'API spec not found'
            }, status=status.HTTP_404_NOT_FOUND)
    
    @action(detail=True, methods=['get'])
    def results(self, request, pk=None):
        """Get detailed results for a test run"""
        test_run = self.get_object()
        results = TestResult.objects.filter(test_run=test_run)
        serializer = TestResultSerializer(results, many=True)
        return Response(serializer.data)


@api_view(['GET', 'POST'])
def test_configuration(request, spec_id):
    """Get or update test configuration"""
    try:
        spec = APISpec.objects.get(id=spec_id)
        config, created = TestConfiguration.objects.get_or_create(
            spec=spec,
            defaults={'allowed_error_codes': [400, 401, 403, 404, 422]}
        )
        
        if request.method == 'GET':
            serializer = TestConfigurationSerializer(config)
            return Response(serializer.data)
        
        elif request.method == 'POST':
            serializer = TestConfigurationSerializer(config, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
            
    except APISpec.DoesNotExist:
        return Response({
            'error': 'API spec not found'
        }, status=status.HTTP_404_NOT_FOUND)


@api_view(['GET'])
def flaky_endpoints(request):
    """Get list of flaky endpoints"""
    flaky = FlakyEndpoint.objects.filter(is_active=True).select_related('endpoint')
    serializer = FlakyEndpointSerializer(flaky, many=True)
    return Response(serializer.data)


@api_view(['GET'])
def dashboard_stats(request):
    """Get dashboard statistics"""
    # Get latest test runs
    recent_runs = TestRun.objects.filter(
        status='completed',
        started_at__gte=datetime.now() - timedelta(days=7)
    )
    
    if not recent_runs.exists():
        return Response({
            'total_endpoints': 0,
            'success_rate': 0,
            'avg_response_time': 0,
            'flaky_endpoints': 0,
            'total_runs': 0
        })
    
    # Calculate stats
    total_endpoints = sum(run.total_endpoints for run in recent_runs)
    total_passed = sum(run.passed for run in recent_runs)
    success_rate = (total_passed / total_endpoints * 100) if total_endpoints > 0 else 0
    
    # Get average response time from recent results
    recent_results = TestResult.objects.filter(
        test_run__in=recent_runs
    )
    avg_response_time = recent_results.aggregate(
        avg_time=models.Avg('response_time')
    )['avg_time'] or 0
    
    flaky_count = FlakyEndpoint.objects.filter(is_active=True).count()
    
    return Response({
        'total_endpoints': Endpoint.objects.count(),
        'success_rate': round(success_rate, 1),
        'avg_response_time': round(avg_response_time),
        'flaky_endpoints': flaky_count,
        'total_runs': recent_runs.count()
    })


@api_view(['POST'])
def generate_export(request):
    """Generate and download export report"""
    spec_id = request.data.get('spec_id')
    format_type = request.data.get('format', 'html')
    period = request.data.get('period', '7d')
    options = request.data.get('options', {})
    
    try:
        spec = APISpec.objects.get(id=spec_id)
        
        # Generate report
        report_path = generate_report(
            spec=spec,
            format_type=format_type,
            period=period,
            **options
        )
        
        # Create export record
        export_report = ExportReport.objects.create(
            spec=spec,
            format=format_type,
            period=period,
            include_details=options.get('include_details', True),
            include_charts=options.get('include_charts', True),
            include_raw_data=options.get('include_raw_data', False),
            file_size=os.path.getsize(report_path)
        )
        
        export_report.file_path.name = os.path.relpath(report_path, settings.MEDIA_ROOT)
        export_report.save()
        
        return Response({
            'message': 'Report generated successfully',
            'download_url': f'/api/exports/{export_report.id}/download/',
            'file_size': export_report.file_size
        })
        
    except APISpec.DoesNotExist:
        return Response({
            'error': 'API spec not found'
        }, status=status.HTTP_404_NOT_FOUND)
    except Exception as e:
        return Response({
            'error': f'Failed to generate report: {str(e)}'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
def download_export(request, export_id):
    """Download generated export report"""
    try:
        export_report = ExportReport.objects.get(id=export_id)
        
        if not export_report.file_path or not os.path.exists(export_report.file_path.path):
            return Response({
                'error': 'Report file not found'
            }, status=status.HTTP_404_NOT_FOUND)
        
        with open(export_report.file_path.path, 'rb') as f:
            response = HttpResponse(f.read())
            
        content_types = {
            'html': 'text/html',
            'json': 'application/json',
            'csv': 'text/csv'
        }
        
        response['Content-Type'] = content_types.get(export_report.format, 'application/octet-stream')
        response['Content-Disposition'] = f'attachment; filename="{os.path.basename(export_report.file_path.name)}"'
        
        return response
        
    except ExportReport.DoesNotExist:
        return Response({
            'error': 'Export report not found'
        }, status=status.HTTP_404_NOT_FOUND)


@api_view(['GET'])
def recent_exports(request):
    """Get list of recent export reports"""
    exports = ExportReport.objects.all().order_by('-created_at')[:10]
    serializer = ExportReportSerializer(exports, many=True)
    return Response(serializer.data)