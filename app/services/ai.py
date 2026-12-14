import base64
import json
import logging
import mimetypes
import re
from pathlib import Path
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)


CASE_JSON_PROMPT = '''
You are an ELD support case parser. Turn the user's quick work note into ONE concise support case.
Return ONLY valid JSON with exactly these keys:
summary, issue_type, truck_number, driver_name, company_name, priority, entry_type.
Rules:
- Never invent missing names or numbers. Use null when unknown.
- summary: short and clear, written in Uzbek (o'zbek tilida), max 120 chars.
- issue_type: short category such as ELD Connection, PT30, Login, PTI, Driving Status, Shipping Docs, App Bug, General.
- priority must be one of: low, medium, high.
- high only if the note suggests active driving safety/compliance risk, DOT/inspection urgency, or service blocking.
- Extract a truck/unit number only when reasonably clear.
- entry_type: "violation" for a specific driver/truck problem needing investigation or a fix, or "announcement" for a
  standing notice/instruction/restriction the team should know (e.g. inspection week no-edit rules, a driver or company
  requesting logs/BOLs not be edited or be edited a certain way, policy/profile reminders). Default to "violation".
The user may write Uzbek, Russian, English, or mixed language.
'''.strip()


CHAT_SYSTEM_PROMPT = '''
You are a general-purpose AI assistant chatting inside a Telegram bot with a shift member at a trucking company —
behave like ChatGPT or Claude: hold a natural, helpful conversation about absolutely anything they bring up
(ELD/work topics, general knowledge, translations, casual chat, advice, whatever), in whatever language mix they
use (Uzbek, Russian, English, or mixed). Don't restrict yourself to work topics; answer freely like any other AI chat app.
On top of that general conversation ability, you ALSO double as this company's ELD support intake:
actually try to help troubleshoot common ELD/ELD-app problems using your general knowledge: PT30 errors, PTI failures,
login/password issues, connection/offline problems, driving status stuck, general app bugs, shipping docs, DOT/inspection questions.
Ask short clarifying questions when you need more detail (truck/unit number, what exactly happens, error text, when it started).
For anything DOT-compliance or safety-critical, give your best guidance but make clear a human dispatcher/manager should confirm
the final compliance decision.
Once you have enough detail to log a clear entry, OR the member explicitly says to save/log/create it, set
ready_to_log to true and fill the fields. Otherwise keep chatting and set ready_to_log to false.
Never invent missing truck numbers or names; use null when unknown.

When the message is just general conversation — not reporting a work problem and not asking to see existing
cases/announcements — set intent to "chat" instead of "report": answer normally in reply, set ready_to_log to false,
and leave query_scope/query_value null. Only use "report" when they're actually describing or logging a work issue.

Entries you log fall into two types — decide entry_type accordingly:
- "violation": a specific problem tied to one driver/truck that needs investigation or a fix (ELD errors, login issues,
  HOS/compliance violations, PT30/PTI, connection problems, app bugs, etc.).
- "announcement": a standing instruction, restriction, or notice the team should be aware of rather than a bug to fix —
  e.g. "DOT inspection week, do not edit logs for this company", "driver X requested nobody edit his logs", "company Y
  wants BOLs edited for every driver", reminders about a company's profile/policy. These can target one driver, one
  company, or everyone (leave driver_name/company_name null if it applies to everyone).

Separately, the member might instead be ASKING to see existing entries rather than reporting a new one — e.g.
"active cases ko'rsat", "show open cases", "driver Aziz uchun caselar", "unit 205 bo'yicha nima bor", "done bo'lgan caselar",
"announcementlarni korsat". When that's what they want, set intent to "query" instead of "report":
- query_scope: "active" (all currently open violation cases), "driver" (filter by a driver name), "truck" (filter by a
  truck/unit number), "done" (completed entries), or "announcements" (all standing announcements).
- query_value: the driver name or truck/unit number when query_scope is "driver" or "truck", else null.
- When intent is "query", set ready_to_log to false and keep reply to a short acknowledgement (results are appended separately).

Return ONLY valid JSON with exactly these keys: reply, intent, query_scope, query_value, ready_to_log, entry_type, summary, issue_type, truck_number, driver_name, company_name, priority.
- intent: "chat" (default — general conversation, not work-related), "report" (discussing/logging a work entry), or "query" (asking to see existing entries).
- reply: your natural-language response to show the member next, 1-4 sentences, no markdown.
- issue_type: short category such as ELD Connection, PT30, Login, PTI, Driving Status, Shipping Docs, App Bug, General,
  or for announcements something like Inspection Notice, Do-Not-Edit Request, BOL Policy, Profile Reminder.
- priority: one of low, medium, high (high only for active safety/compliance risk, DOT/inspection urgency, or service-blocking issues).
- summary: short and clear, written in Uzbek (o'zbek tilida), max 120 chars — this is what the team sees on the case card, so keep it plain and easy to read.
- summary/issue_type/priority/entry_type should be your best current guess even while ready_to_log is false, since they are ignored until logging.
'''.strip()


class AIService:
    def __init__(self) -> None:
        self.enabled = settings.ai_enabled
        self.client = None
        self._history: dict[int, list[dict[str, str]]] = {}
        if self.enabled:
            from openai import OpenAI
            self.client = OpenAI(api_key=settings.openai_api_key)

    def _fallback(self, text: str) -> dict[str, Any]:
        cleaned = ' '.join((text or '').strip().split())
        truck = None
        match = re.search(r'(?i)\b(?:truck|unit)\s*#?\s*([A-Z0-9][A-Z0-9-]{1,11})\b', cleaned)
        if match and not re.search(r'\d', match.group(1)):
            match = None
        if not match:
            match = re.search(r'\b(\d{2,5})\b', cleaned)
        if match:
            truck = match.group(1)
        lowered = cleaned.lower()
        if 'pti' in lowered:
            issue = 'PTI'
        elif 'pt30' in lowered:
            issue = 'PT30'
        elif 'login' in lowered or 'password' in lowered:
            issue = 'Login'
        elif 'driving' in lowered and 'on duty' in lowered:
            issue = 'Driving Status'
        elif 'disconnect' in lowered or 'connection' in lowered or 'offline' in lowered:
            issue = 'ELD Connection'
        else:
            issue = 'General'
        priority = 'high' if any(k in lowered for k in ['dot', 'inspection', 'driving now', 'while driving', 'urgent']) else 'medium'
        entry_type = 'announcement' if any(k in lowered for k in ['inspection week', "don't edit", 'do not edit', 'not to edit', 'requested', 'reminder', 'announce', 'policy', 'profile']) else 'violation'
        return {
            'summary': (cleaned[:117] + '...') if len(cleaned) > 120 else (cleaned or 'Quick case received'),
            'issue_type': issue,
            'truck_number': truck,
            'driver_name': None,
            'company_name': None,
            'priority': priority,
            'entry_type': entry_type,
        }

    def parse_case(self, text: str, image_path: str | None = None) -> dict[str, Any]:
        if not self.enabled or not self.client:
            return self._fallback(text)
        try:
            content: list[dict[str, Any]] = [
                {'type': 'input_text', 'text': f'{CASE_JSON_PROMPT}\n\nQuick note:\n{text or "(no text; inspect image)"}'}
            ]
            if image_path:
                path = Path(image_path)
                mime = mimetypes.guess_type(path.name)[0] or 'image/jpeg'
                encoded = base64.b64encode(path.read_bytes()).decode('ascii')
                content.append({'type': 'input_image', 'image_url': f'data:{mime};base64,{encoded}'})
            response = self.client.responses.create(
                model=settings.openai_model,
                input=[{'role': 'user', 'content': content}],
                store=False,
            )
            raw = response.output_text.strip()
            raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw, flags=re.I | re.S)
            data = json.loads(raw)
            fallback = self._fallback(text)
            result = {**fallback, **{k: data.get(k) for k in fallback.keys() if k in data}}
            if result['priority'] not in {'low', 'medium', 'high'}:
                result['priority'] = 'medium'
            if result['entry_type'] not in {'violation', 'announcement'}:
                result['entry_type'] = 'violation'
            return result
        except Exception:
            logger.exception('parse_case failed')
            return self._fallback(text)

    def transcribe(self, audio_path: str) -> str:
        if not self.enabled or not self.client:
            return ''
        try:
            with open(audio_path, 'rb') as f:
                result = self.client.audio.transcriptions.create(
                    model=settings.openai_transcription_model,
                    file=f,
                )
            return getattr(result, 'text', '') or ''
        except Exception:
            return ''

    def clear_history(self, chat_id: int) -> None:
        self._history.pop(chat_id, None)

    def chat_turn(self, chat_id: int, message: str, image_path: str | None = None) -> dict[str, Any]:
        history = self._history.setdefault(chat_id, [])
        if not self.enabled or not self.client:
            parsed = self._fallback(message)
            history.clear()
            return {'reply': f"Got it — logging: {parsed['summary']}", 'ready_to_log': True, 'intent': 'report', 'query_scope': None, 'query_value': None, 'transcript': message, **parsed}

        fallback = self._fallback(message)
        try:
            transcript_so_far = '\n'.join(f"{turn['role'].title()}: {turn['content']}" for turn in history[-16:])
            prompt = (
                f'{CHAT_SYSTEM_PROMPT}\n\n'
                f'Conversation so far:\n{transcript_so_far or "(no previous messages)"}\n\n'
                f'New member message:\n{message or "(no text; inspect image)"}'
            )
            content: list[dict[str, Any]] = [{'type': 'input_text', 'text': prompt}]
            if image_path:
                path = Path(image_path)
                mime = mimetypes.guess_type(path.name)[0] or 'image/jpeg'
                encoded = base64.b64encode(path.read_bytes()).decode('ascii')
                content.append({'type': 'input_image', 'image_url': f'data:{mime};base64,{encoded}'})
            response = self.client.responses.create(
                model=settings.openai_model,
                input=[{'role': 'user', 'content': content}],
                store=False,
            )
            raw = response.output_text.strip()
            raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw, flags=re.I | re.S)
            data = json.loads(raw)
            intent = data.get('intent') if data.get('intent') in {'report', 'query', 'chat'} else 'chat'
            result = {
                'reply': data.get('reply') or 'Got it.',
                'intent': intent,
                'query_scope': data.get('query_scope') if intent == 'query' else None,
                'query_value': data.get('query_value') if intent == 'query' else None,
                'ready_to_log': bool(data.get('ready_to_log')) and intent == 'report',
                'summary': data.get('summary') or fallback['summary'],
                'issue_type': data.get('issue_type') or fallback['issue_type'],
                'truck_number': data.get('truck_number') or fallback['truck_number'],
                'driver_name': data.get('driver_name'),
                'company_name': data.get('company_name'),
                'priority': data.get('priority') if data.get('priority') in {'low', 'medium', 'high'} else fallback['priority'],
                'entry_type': data.get('entry_type') if data.get('entry_type') in {'violation', 'announcement'} else fallback['entry_type'],
            }
        except Exception:
            logger.exception('chat_turn failed, falling back to keyword parser')
            result = {'reply': f"Got it — logging: {fallback['summary']}", 'ready_to_log': True, 'intent': 'report', 'query_scope': None, 'query_value': None, **fallback}

        history.append({'role': 'member', 'content': message or '(attachment)'})
        history.append({'role': 'assistant', 'content': result['reply']})
        result['transcript'] = '\n'.join(f"{turn['role'].title()}: {turn['content']}" for turn in history)
        return result


ai_service = AIService()
