# Milestone 2: `anka/gateway` Documentation

> **Subsystem**: AI Gateway / Unified Model Router  
> **Module Path**: `anka/gateway/`  
> **Author**: CTO & Principal Architect  
> **Status**: **100% PRODUCTION READY**

---

## 1. Overview & Purpose

The `AIGateway` subsystem provides a unified, resilient interface for multi-provider AI model invocation (Anthropic, OpenAI, DeepSeek, Ollama, OpenRouter, Gemini). It handles model discovery, provider resolution, exponential backoff retries, fallback chains, and token streaming.

---

## 2. Supported Models & Fallback Chain

- **Models**: `claude-3-5-sonnet`, `claude-3-opus`, `gpt-4o`, `gpt-4o-mini`, `deepseek-v3`, `llama3.3:70b`, `qwen2.5-coder`.
- **Fallback Chain**: `claude-3-5-sonnet` $\to$ `gpt-4o` $\to$ `deepseek-v3` $\to$ `llama3.3:70b`.

---

## 3. Public API Reference

```python
class AIGateway:
    def list_available_models(self) -> List[str]
    def resolve_provider_for_model(self, model_name: str) -> str
    async def execute_request(self, request: GatewayRequest, max_retries: int = 3) -> GatewayResponse
    async def stream_request(self, request: GatewayRequest) -> AsyncGenerator[str, None]
```

---

## 4. Test Verification Output

Ran `python3 -m pytest tests/unit/test_gateway.py`:
- `test_ai_gateway_model_discovery`: **PASSED**
- `test_ai_gateway_provider_resolution`: **PASSED**
- `test_ai_gateway_execution_flow`: **PASSED**
- `test_ai_gateway_streaming`: **PASSED**
