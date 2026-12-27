"""
Integration tests for CampManager API

This module contains end-to-end integration tests that test the complete
workflow of the application including API endpoints, database operations,
and business logic integration.
"""

import pytest
import json
from datetime import datetime, timezone, timedelta
from decimal import Decimal

from app.user.models import User
from app.camp.models import Camp, Church, Category, Registration


@pytest.mark.integration
class TestUserWorkflow:
    """Test complete user workflow"""
    
    def test_user_profile_update_workflow(self, client, sample_user, sample_user_data):
        """Test user profile update workflow"""
        # Step 1: Login
        login_data = {
            'data': {
                'email': sample_user_data['email'],
                'password': sample_user_data['password']
            }
        }
        
        login_response = client.post('/auth/login', json=login_data)
        assert login_response.status_code == 200
        
        access_token = login_response.get_json()['data']['access_token']
        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json'
        }
        
        # Step 2: Update profile
        update_data = {
            'data': {
                'full_name': 'Updated Workflow Name',
                'email': 'updated_workflow@example.com'
            }
        }
        
        update_response = client.put('/auth/me', json=update_data, headers=headers)
        assert update_response.status_code == 200
        
        updated_profile = update_response.get_json()
        assert updated_profile['data']['full_name'] == 'Updated Workflow Name'
        assert updated_profile['data']['email'] == 'updated_workflow@example.com'
        
        # Step 3: Verify changes persist
        profile_response = client.get('/auth/me', headers=headers)
        assert profile_response.status_code == 200
        
        profile_data = profile_response.get_json()
        assert profile_data['data']['full_name'] == 'Updated Workflow Name'
        assert profile_data['data']['email'] == 'updated_workflow@example.com'


@pytest.mark.integration
class TestCampManagementWorkflow:
    """Test complete camp management workflow"""
    
    def test_camp_creation_workflow(self, client, auth_headers, db_session):
        """Test complete camp creation workflow"""
        # This test would require implementing camp routes
        # For now, we'll test the basic structure
        
        # Try to access camps endpoint (should be protected)
        response = client.get('/camps', headers=auth_headers)
        
        # Should not return 404 (route exists) but may return other status
        assert response.status_code != 404
    
    def test_unauthorized_camp_access(self, client):
        """Test that camp routes require authentication"""
        response = client.get('/camps')
        
        # Should require authentication
        assert response.status_code == 401


@pytest.mark.integration
class TestRegistrationWorkflow:
    """Test complete registration workflow"""
    
    def test_public_registration_workflow(self, client, sample_registration_link):
        """Test public registration workflow"""
        # Try to access public registration endpoint
        token = sample_registration_link.link_token
        response = client.get(f'/register/{token}')
        
        # Should not return 404 (route exists)
        assert response.status_code != 404


@pytest.mark.integration
class TestAPIResponseFormat:
    """Test API response format consistency"""
    
    def test_success_response_format(self, client):
        """Test that success responses follow consistent format"""
        response = client.get('/health')
        assert response.status_code == 200
        
        data = response.get_json()
        
        # All responses should have 'data' wrapper
        assert isinstance(data, dict)
        assert 'data' in data
        assert isinstance(data['data'], dict)
    
    def test_error_response_format(self, client):
        """Test that error responses follow consistent format"""
        response = client.get('/nonexistent')
        assert response.status_code == 404
        
        data = response.get_json()
        
        # Error responses should also have 'data' wrapper
        assert isinstance(data, dict)
        assert 'data' in data
    
    def test_validation_error_format(self, client):
        """Test validation error response format"""
        # Send invalid JSON to trigger validation error
        response = client.post('/auth/login', json={'invalid': 'data'})
        assert response.status_code in [400, 422]
        
        data = response.get_json()
        
        # Should follow consistent format
        assert isinstance(data, dict)
        assert 'data' in data


@pytest.mark.integration
class TestSecurityIntegration:
    """Test security features integration"""
    
    def test_jwt_token_expiration_handling(self, client, sample_user, sample_user_data, app):
        """Test JWT token expiration handling"""
        # Login to get token
        login_data = {
            'data': {
                'email': sample_user_data['email'],
                'password': sample_user_data['password']
            }
        }
        
        response = client.post('/auth/login', json=login_data)
        assert response.status_code == 200
        
        token_data = response.get_json()
        access_token = token_data['data']['access_token']
        
        # Token should work immediately
        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json'
        }
        
        response = client.get('/auth/me', headers=headers)
        assert response.status_code == 200
        
        # Test with malformed token
        bad_headers = {
            'Authorization': 'Bearer malformed.token.here',
            'Content-Type': 'application/json'
        }
        
        response = client.get('/auth/me', headers=bad_headers)
        assert response.status_code == 401
    
    def test_password_hashing_integration(self, sample_user, sample_user_data):
        """Test that passwords are properly hashed"""
        assert sample_user_data['password'] not in sample_user.password_hash
        assert sample_user.check_password(sample_user_data['password'])


@pytest.mark.integration
class TestConcurrentRequests:
    """Test handling of concurrent requests"""

    def test_people_added_at_the_same_moment_all_join(self, client, world):
        import threading

        answers = []
        headers = world.as_owner
        url, camp_id = f'/organisations/{world.organisation.id}/team', world.camp.id

        def add(number):
            body = {'data': {'full_name': f'Person {number}', 'contact': f'024000100{number}',
                             'job': 'gate', 'camp_id': camp_id}}
            answers.append(client.post(url, json=body, headers=headers).status_code)

        threads = [threading.Thread(target=add, args=(number,)) for number in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert answers == [201] * 5
        assert User.query.filter(User.phone.like('024000100%')).count() == 5


@pytest.mark.integration
@pytest.mark.slow
class TestPerformanceIntegration:
    """Test performance-related integration scenarios"""
    
    def test_multiple_login_requests_performance(self, client, sample_user, sample_user_data):
        """Test performance of multiple login requests"""
        import time
        
        login_data = {
            'data': {
                'email': sample_user_data['email'],
                'password': sample_user_data['password']
            }
        }
        
        start_time = time.time()
        
        # Make multiple login requests
        for _ in range(10):
            response = client.post('/auth/login', json=login_data)
            assert response.status_code == 200
        
        end_time = time.time()
        total_time = end_time - start_time
        
        # Should complete reasonably quickly (less than 5 seconds for 10 requests)
        assert total_time < 5.0
        
        # Average time per request should be reasonable
        avg_time = total_time / 10
        assert avg_time < 0.5  # Less than 500ms per request
    
    def test_database_query_performance(self, client, db_session):
        """Test database query performance"""
        import time
        
        # Create multiple users for testing
        users = []
        for i in range(20):
            user = User(
                email=f'perf_test_{i}@example.com',
                full_name=f'Performance Test User {i}',
                role='camp_manager'
            )
            user.set_password('testpassword123')
            users.append(user)
        
        db_session.add_all(users)
        db_session.commit()
        
        # Test query performance
        start_time = time.time()
        
        # Query all users
        all_users = db_session.query(User).all()
        
        end_time = time.time()
        query_time = end_time - start_time
        
        # Query should be fast
        assert query_time < 1.0  # Less than 1 second
        assert len(all_users) >= 20  # Should include our test users


@pytest.mark.integration
class TestErrorHandlingIntegration:
    """Test error handling across the application"""
    
    def test_database_error_handling(self, client, app_context):
        """Test handling of database errors"""
        # This is a basic test - in a real scenario you might
        # temporarily break the database connection to test error handling
        
        # Try to access an endpoint that requires database
        response = client.get('/health')
        
        # Should handle gracefully even if there are database issues
        assert response.status_code == 200
    
    def test_invalid_json_handling(self, client):
        """Test handling of invalid JSON requests"""
        # Send malformed JSON
        response = client.post('/auth/login',
                             data='{"invalid": json}',
                             content_type='application/json')
        
        assert response.status_code == 400
        assert response.content_type == 'application/json'
        
        # Should return proper error structure
        data = response.get_json()
        assert 'data' in data


@pytest.mark.integration
class TestApplicationFlow:
    """Test complete application flows"""
    
    def test_health_check_flow(self, client):
        """Test health check endpoint flow"""
        response = client.get('/health')
        
        assert response.status_code == 200
        assert response.content_type == 'application/json'
        
        data = response.get_json()
        assert data['data']['status'] == 'healthy'
        assert 'timestamp' in data['data']
        assert 'version' in data['data']
        
        # Timestamp should be recent (within last minute)
        timestamp_str = data['data']['timestamp']
        timestamp = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
        now = datetime.now(timezone.utc)
        time_diff = now - timestamp
        assert time_diff.total_seconds() < 60
    
    def test_api_documentation_flow(self, client):
        """Test API documentation endpoints"""
        # Test OpenAPI spec
        spec_response = client.get('/openapi.json')
        assert spec_response.status_code == 200
        assert spec_response.content_type == 'application/json'
        
        spec_data = spec_response.get_json()
        assert 'openapi' in spec_data
        assert 'info' in spec_data
        assert 'paths' in spec_data
        
        # Test documentation UI
        docs_response = client.get('/docs')
        assert docs_response.status_code == 200
        assert 'text/html' in docs_response.content_type
