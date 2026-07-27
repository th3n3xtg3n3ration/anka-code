# Milestone 3: `anka/conversation` Documentation

> **Subsystem**: Reusable UI-Agnostic Conversation Engine SDK  
> **Module Path**: `anka/conversation/`  
> **Author**: CTO & Principal Engineer  
> **Status**: **100% PRODUCTION READY**

---

## 1. Overview & Purpose

The `anka/conversation` package delivers a UI-agnostic Conversation Engine SDK that decouples all multi-turn LLM interaction, session persistence, and history context building from any presentation tier (CLI, TUI, REST API, VSCode Extension).

---

## 2. Public API Reference

```python
class SessionManager:
    def get_or_create_session(self, session_id: Optional[str] = None) -> ConversationSession
    def save_session(self, session: ConversationSession) -> None

class ConversationEngine:
    async def execute_turn(
        self,
        user_prompt: str,
        session_id: Optional[str] = None,
        override_model: Optional[str] = None,
    ) -> AsyncGenerator[TurnStreamChunk, None]
```

---

## 3. Test Verification Output

Ran `python3 -m pytest tests/unit/test_conversation.py`:
- `test_session_manager_crud`: **PASSED**
- `test_conversation_engine_turn_execution`: **PASSED**
