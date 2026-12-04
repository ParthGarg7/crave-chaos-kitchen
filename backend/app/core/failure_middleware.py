"""
FastAPI Middleware for Failure Injection
Intercepts requests and applies failure scenarios
"""
import asyncio
import time
import random
from typing import Optional
from fastapi import Request, Response
import jwt  # PyJWT (see requirements.txt: python-jose had no fix for CVE-2026-85394)
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.failure_config import failure_simulator, FailureType
from app.core.config import settings
from app.core.logging import logger


# ── Scenario name → Niramay failure_tag mapping ──────────────────────────────
# These strings are the integration contract with Niramay's causal engine.
# Niramay maps these exact strings to healing actions. If CRAVE sends a
# string that isn't in this map, Niramay falls back to anomaly_reason
# detection which is less precise and may route to the wrong action.
#
# IMPORTANT: Do not change these values without coordinating with Niramay.
# See NIRAMAY_IMPLEMENTATION.md CHANGE 4 for the matching TAG_MAP.
SCENARIO_TO_TAG = {
    "database_error":    "database_error",
    "service_overload":  "service_unavailable",   # NOT "service_overload"
    "config_error":      "config_error",
    "rate_limiting":     "rate_limiting",
    "payment_timeout":   "payment_timeout",
    "maps_dependency":   "dependency",             # shortened to match Niramay
    "stripe_dependency": "dependency",             # unified with maps_dependency
    "auth_expiration":   "auth_expiration",
    "validation_error":  "none",                   # 400s are not healing-worthy
}


class FailureSimulationMiddleware(BaseHTTPMiddleware):
    """
    Middleware that intercepts HTTP requests and injects failures
    based on configured scenarios
    """
    
    async def dispatch(self, request: Request, call_next) -> Response:
        """Process each request through the failure simulator"""
        
        # Get request info
        endpoint = request.url.path
        method = request.method
        client_ip = request.client.host if request.client else "unknown"
        
        # Try to get user ID from JWT token if available
        user_id = None
        auth_header = request.headers.get("authorization")
        if auth_header and auth_header.startswith("Bearer "):
            # Extract user ID from token (simplified)
            # In production, decode the JWT properly
            user_id = self._extract_user_from_token(auth_header)
        
        # Check if this request should fail
        scenario = failure_simulator.should_fail_request(
            endpoint=endpoint,
            method=method,
            user_id=user_id,
            client_ip=client_ip
        )
        
        if scenario:
            if scenario.failure_type == FailureType.RATE_LIMIT:
                limited = await self._check_rate_limit_only(request, scenario, client_ip)
                if not limited:
                    failure_simulator.record_request(failed=False)
                    return await call_next(request)

            # Map scenario name to Niramay-compatible failure_tag.
            # Uses SCENARIO_TO_TAG for precise mapping; falls back to
            # failure_type.value for unknown/new scenarios.
            scenario_key = scenario.name or scenario.failure_type.value
            request.state.observation_failure_type = SCENARIO_TO_TAG.get(
                scenario_key, scenario_key
            )
            
            logger.info(
                f"Injecting failure: {scenario.name or scenario.failure_type.value} for {method} {endpoint}"
            )
            failure_simulator.record_request(failed=True)
            return await self._inject_failure(request, scenario, client_ip)
        
        # Record successful request
        failure_simulator.record_request(failed=False)
        
        # Continue with normal request
        return await call_next(request)
    
    def _extract_user_from_token(self, auth_header: str) -> Optional[str]:
        """Extract user ID from JWT token."""
        try:
            token = auth_header.split(" ", 1)[1]
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
            user_id = payload.get("sub")
            return str(user_id) if user_id is not None else None
        except (jwt.PyJWTError, IndexError, ValueError):
            return None
    
    async def _inject_failure(
        self, 
        request: Request, 
        scenario, 
        client_ip: str
    ) -> Response:
        """Inject the appropriate failure based on scenario type"""
        
        failure_type = scenario.failure_type
        
        if failure_type == FailureType.RATE_LIMIT:
            return await self._inject_rate_limit(request, scenario, client_ip)
        
        elif failure_type == FailureType.TIMEOUT:
            return await self._inject_timeout(request, scenario)
        
        elif failure_type == FailureType.AUTHENTICATION:
            return self._inject_auth_failure(request, scenario)
        
        elif failure_type == FailureType.AUTHORIZATION:
            return self._inject_forbidden(request, scenario)
        
        elif failure_type == FailureType.SERVER_ERROR:
            return self._inject_server_error(request, scenario)
        
        elif failure_type == FailureType.SERVICE_UNAVAILABLE:
            return self._inject_service_unavailable(request, scenario)
        
        elif failure_type == FailureType.BAD_REQUEST:
            return self._inject_bad_request(request, scenario)
        
        elif failure_type == FailureType.DEPENDENCY:
            return self._inject_dependency_failure(request, scenario)
        
        elif failure_type == FailureType.CONFIGURATION:
            return self._inject_config_error(request, scenario)
        
        # Default fallback
        return self._inject_server_error(request, scenario)

    def _failure_context(self, request: Request, scenario) -> dict:
        return {
            "scenario": scenario.name or scenario.failure_type.value,
            "endpoint": request.url.path,
            "method": request.method,
        }

    async def _check_rate_limit_only(self, request, scenario, client_ip: str) -> bool:
        """Only check and increment counters, return True if request must be blocked."""
        endpoint = request.url.path
        key = f"{client_ip}:{endpoint}"
        return await failure_simulator.check_rate_limit(key, scenario)
    
    async def _inject_rate_limit(self, request, scenario, client_ip: str) -> Response:
        """Inject rate limit failure (429)"""
        # Rate-limit breach only: this response is returned when counter exceeded.
        return JSONResponse(
            status_code=429,
            content={
                "error": "RateLimitExceeded",
                "message": scenario.error_message or "Rate limit exceeded.",
                "retry_after": scenario.rate_limit_window,
                "affected_api": self._failure_context(request, scenario),
            },
            headers={"Retry-After": str(scenario.rate_limit_window)}
        )
    
    async def _inject_timeout(self, request: Request, scenario) -> Response:
        """Inject timeout failure (408/504)"""
        # Simulate delay before timeout
        delay = scenario.timeout_seconds or random.uniform(5, 15)
        await asyncio.sleep(delay)
        
        # Return gateway timeout
        return JSONResponse(
            status_code=504,
            content={
                "error": "GatewayTimeout",
                "message": scenario.error_message or "Request timed out. Please try again.",
                "timeout_seconds": delay,
                "affected_api": self._failure_context(request, scenario),
            }
        )
    
    def _inject_auth_failure(self, request: Request, scenario) -> Response:
        """Inject authentication failure (401)"""
        return JSONResponse(
            status_code=401,
            content={
                "error": "Unauthorized",
                "message": scenario.error_message or "Authentication required. Please log in.",
                "auth_url": "/api/auth/login",
                "affected_api": self._failure_context(request, scenario),
            },
            headers={"WWW-Authenticate": "Bearer"}
        )
    
    def _inject_forbidden(self, request: Request, scenario) -> Response:
        """Inject authorization failure (403)"""
        return JSONResponse(
            status_code=403,
            content={
                "error": "Forbidden",
                "message": scenario.error_message or "You don't have permission to access this resource.",
                "required_role": "admin",
                "affected_api": self._failure_context(request, scenario),
            }
        )
    
    def _inject_server_error(self, request: Request, scenario) -> Response:
        """Inject server error (500)"""
        error_messages = [
            "Internal server error occurred.",
            "Database connection failed.",
            "Unexpected error processing request.",
            "Service encountered an error."
        ]
        
        return JSONResponse(
            status_code=500,
            content={
                "error": "InternalServerError",
                "message": scenario.error_message or random.choice(error_messages),
                "request_id": f"req_{random.randint(10000, 99999)}",
                "timestamp": time.time(),
                "affected_api": self._failure_context(request, scenario),
            }
        )
    
    def _inject_service_unavailable(self, request: Request, scenario) -> Response:
        """Inject service unavailable (503)"""
        return JSONResponse(
            status_code=503,
            content={
                "error": "ServiceUnavailable",
                "message": scenario.error_message or "Service temporarily unavailable. Please try again later.",
                "retry_after": 30,
                "affected_api": self._failure_context(request, scenario),
            },
            headers={"Retry-After": "30"}
        )
    
    def _inject_bad_request(self, request: Request, scenario) -> Response:
        """Inject bad request error (400)"""
        validation_errors = {
            "field_errors": [
                {"field": "quantity", "message": "Must be greater than 0"},
                {"field": "item_id", "message": "Invalid item ID format"},
                {"field": "address", "message": "Delivery address is required"}
            ]
        }
        
        return JSONResponse(
            status_code=400,
            content={
                "error": "BadRequest",
                "message": scenario.error_message or "Invalid request data.",
                "validation_errors": validation_errors["field_errors"],
                "affected_api": self._failure_context(request, scenario),
            }
        )
    
    def _inject_dependency_failure(self, request: Request, scenario) -> Response:
        """Inject dependency failure (502/503/504)"""
        dependency_errors = [
            {
                "status": 502,
                "error": "BadGateway",
                "message": "Payment gateway returned an invalid response."
            },
            {
                "status": 503,
                "error": "ServiceUnavailable",
                "message": "External service temporarily unavailable."
            },
            {
                "status": 504,
                "error": "GatewayTimeout",
                "message": "External service did not respond in time."
            }
        ]
        
        error = random.choice(dependency_errors)
        
        return JSONResponse(
            status_code=error["status"],
            content={
                "error": error["error"],
                "message": scenario.error_message or error["message"],
                "dependency": "external_service",
                "retry_after": 60,
                "affected_api": self._failure_context(request, scenario),
            },
            headers={"Retry-After": "60"}
        )
    
    def _inject_config_error(self, request: Request, scenario) -> Response:
        """Inject configuration error (500)"""
        return JSONResponse(
            status_code=500,
            content={
                "error": "ConfigurationError",
                "message": scenario.error_message or "Service configuration error.",
                "details": "Missing required environment variable: API_KEY",
                "contact": "support@fooddelivery.com",
                "affected_api": self._failure_context(request, scenario),
            }
        )
