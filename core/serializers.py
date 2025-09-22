"""
Serializers for API Contract Crash-Tester
"""
from rest_framework import serializers
from .models import (
    APISpec, Endpoint, TestConfiguration, TestRun, 
    TestResult, FlakyEndpoint, ExportReport
)


class EndpointSerializer(serializers.ModelSerializer):
    class Meta:
        model = Endpoint
        fields = '__all__'


class APISpecSerializer(serializers.ModelSerializer):
    endpoints = EndpointSerializer(many=True, read_only=True)
    
    class Meta:
        model = APISpec
        fields = '__all__'


class TestConfigurationSerializer(serializers.ModelSerializer):
    class Meta:
        model = TestConfiguration
        fields = '__all__'


class TestResultSerializer(serializers.ModelSerializer):
    endpoint = EndpointSerializer(read_only=True)
    
    class Meta:
        model = TestResult
        fields = '__all__'


class TestRunSerializer(serializers.ModelSerializer):
    results = TestResultSerializer(many=True, read_only=True)
    spec_name = serializers.CharField(source='spec.name', read_only=True)
    
    class Meta:
        model = TestRun
        fields = '__all__'


class TestRunSummarySerializer(serializers.ModelSerializer):
    """Lightweight serializer for test run lists"""
    spec_name = serializers.CharField(source='spec.name', read_only=True)
    success_rate = serializers.SerializerMethodField()
    
    class Meta:
        model = TestRun
        fields = [
            'id', 'spec_name', 'trigger', 'status', 'total_endpoints',
            'passed', 'failed', 'warnings', 'started_at', 'completed_at',
            'duration', 'success_rate'
        ]
    
    def get_success_rate(self, obj):
        if obj.total_endpoints > 0:
            return round((obj.passed / obj.total_endpoints) * 100, 1)
        return 0


class FlakyEndpointSerializer(serializers.ModelSerializer):
    endpoint = EndpointSerializer(read_only=True)
    
    class Meta:
        model = FlakyEndpoint
        fields = '__all__'


class ExportReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExportReport
        fields = '__all__'


class SpecUploadSerializer(serializers.Serializer):
    """Serializer for spec file uploads"""
    name = serializers.CharField(max_length=255)
    file = serializers.FileField()
    base_url = serializers.URLField()


class ManualEndpointSerializer(serializers.Serializer):
    """Serializer for manually added endpoints"""
    method = serializers.ChoiceField(choices=Endpoint.HTTP_METHODS)
    path = serializers.CharField(max_length=500)
    description = serializers.CharField(required=False, allow_blank=True)


class ManualSpecSerializer(serializers.Serializer):
    """Serializer for manually created specs"""
    name = serializers.CharField(max_length=255)
    base_url = serializers.URLField()
    endpoints = ManualEndpointSerializer(many=True)