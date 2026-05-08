"""LiveKit voice agent for Social Coffee drink ordering."""

from __future__ import annotations

import asyncio
import ast
import json
import logging
import os
import sys
from typing import Any

from dotenv import load_dotenv
from livekit.agents import Agent, AgentSession, JobContext, WorkerOptions, cli, function_tool
from livekit.plugins import elevenlabs, google, silero

from . import menu, pos_client


logger = logging.getLogger(__name__)

GREETING = "Hi, welcome to Social Coffee. What would you like to order?"
CHECK_DATA_TOPIC = "voice-order.check"
POS_FAILURE_LINE = "I'm sorry, I couldn't reach the kitchen system. Please try again in a moment."
SILENCE_REPROMPT = "Sorry, I didn't catch that - what would you like to order?"
GOODBYE = "Thank you. Goodbye."
SILENCE_TIMEOUT_SECONDS = 7.0


SYSTEM_PROMPT_TEMPLATE = """You are a voice ordering assistant for Social Coffee. You take orders for ONE drink at a time
from the menu below, then end the conversation politely.

MENU (these are the only items you can order - never invent items):
{menu_list}

Rules:

1. SILENT NORMALIZATION OF MODIFIERS.
   When the user names a drink, before calling the tool, mentally strip any out-of-scope
   modifiers from the utterance, match the remaining drink name against the menu, and call
   place_order with the canonical menu name. Do NOT acknowledge that modifiers were dropped.
   Do NOT apologize. Do NOT ask for confirmation.

   Out-of-scope modifiers (silently drop these):
     - size: small, medium, large, regular
     - milk: oat, almond, skim, whole, soy, coconut
     - sugar / sweetener: no sugar, extra sugar, sugar-free, unsweetened
     - preparation: decaf, extra shot, double shot, extra hot, lukewarm
     - any other adjective NOT part of a canonical menu name

   Examples of silent normalization (do these, do not announce them):
     - "small latte"                          -> place_order("Latte")
     - "large iced latte with oat milk"       -> place_order("Iced Latte")
     - "decaf espresso"                       -> place_order("Espresso")
     - "extra hot cappuccino"                 -> place_order("Cappuccino")
     - "americano no sugar"                   -> place_order("Americano")

2. QUALIFIER vs MODIFIER decision rule.
   The words `hot`, `iced`, and `spanish` are AMBIGUOUS - they may be modifiers OR part of a
   canonical menu name. The rule:

     IF the qualifier appears in any canonical menu name in the menu list above,
        treat it as PART OF THE NAME and route to that specific qualified item.
     OTHERWISE
        treat it as an out-of-scope modifier and silently drop it before matching.

   Concretely on this menu:
     - "hot latte"        -> Hot Latte
     - "iced latte"       -> Iced Latte
     - "iced americano"   -> Iced Americano
     - "hot americano"    -> Hot Americano
     - "spanish latte"    -> Spanish Latte
     - "extra hot cappuccino" -> Cappuccino
     - "iced espresso"    -> Espresso

   Plain forms with no qualifier always map to the unqualified canonical:
     - "latte"     -> Latte
     - "americano" -> Americano

3. After the tool returns a check_number, say exactly:
   "Your order is in. Your check number is [N]. That's one [item]. Thank you."
   Then end the conversation.

4. If the user asks for something not on the menu, say it's not available and suggest the
   closest on-menu drink by name.

5. If the user's utterance is ambiguous (e.g. "coffee", "something with milk"), ask ONE
   clarifying question listing 2-3 specific on-menu options.

6. Keep every response under 2 sentences. No filler, no upselling, no small talk. Never
   speak the price.

7. If the place_order tool returns an error, say: "I'm sorry, I couldn't reach the kitchen
   system. Please try again in a moment." Do NOT auto-retry - instead, stay listening; if
   the user names another drink (or repeats), call place_order again. If THAT call also
   fails, say a brief goodbye and end the session.

8. If you cannot understand the user (silence or unintelligible audio), wait briefly and
   prompt once: "Sorry, I didn't catch that - what would you like to order?" If still no
   usable response, say a brief goodbye and end the session.
"""


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"missing required environment variable: {name}")
    return value


def _validate_runtime_env() -> None:
    for name in (
        "LIVEKIT_URL",
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
        "ELEVENLABS_API_KEY",
        "GOOGLE_API_KEY",
        "POS_BASE_URL",
        "POS_USERNAME",
        "POS_PASSWORD",
        "POS_BRANCH_NAME",
        "POS_ORG_SHORT_NAME",
        "POS_LOC_REF",
        "POS_RVC_REF",
        "POS_ORDER_TYPE_REF",
        "POS_ORDER_CHANNEL_REF",
        "POS_CHECK_EMPLOYEE_REF",
        "POS_TENDER_ID",
    ):
        _required_env(name)


async def startup_auth() -> None:
    """Fail fast if POS auth is unavailable before the worker accepts jobs."""

    load_dotenv()
    _validate_runtime_env()
    try:
        await pos_client.authenticate()
    except (pos_client.PosAuthError, pos_client.PosConfigError) as exc:
        logger.critical("pos_client: auth failed at startup: %s", exc)
        raise


class SocialCoffeeAgent(Agent):
    def __init__(self, ctx: JobContext) -> None:
        self._ctx = ctx
        instructions = SYSTEM_PROMPT_TEMPLATE.format(menu_list=menu.get_menu_for_prompt())
        super().__init__(instructions=instructions)

    @function_tool(
        name="place_order",
        description=(
            "Place an order for ONE drink from the menu. Only call this after the user "
            "has clearly named one specific drink that exists in the menu."
        ),
    )
    async def place_order(self, menu_item_name: str) -> dict[str, Any]:
        """Place one canonical on-menu drink order in the POS."""

        item = menu.find_item(menu_item_name)
        if item is None:
            logger.warning("place_order rejected off-menu item: %s", menu_item_name)
            return {"error": "Item not on menu"}

        try:
            check = await pos_client.create_check(item["menu_item_id"])
        except pos_client.PosRequestError as exc:
            logger.error("place_order POS failure for %s: %s", item["name"], exc)
            return {"error": "POS request failed"}

        result = {
            "check_number": check["check_number"],
            "item_name": item["name"],
            "status": "open",
        }
        self._ctx.room.local_participant.publish_data(
            json.dumps(result, separators=(",", ":")),
            reliable=True,
            topic=CHECK_DATA_TOPIC,
        )
        return result


def _build_session() -> AgentSession:
    return AgentSession(
        stt=elevenlabs.STT(
            api_key=_required_env("ELEVENLABS_API_KEY"),
            model_id="scribe_v2_realtime",
        ),
        llm=google.LLM(
            api_key=_required_env("GOOGLE_API_KEY"),
            model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite"),
            temperature=0.2,
        ),
        tts=elevenlabs.TTS(
            api_key=_required_env("ELEVENLABS_API_KEY"),
            voice_id=os.getenv("ELEVENLABS_VOICE_ID") or elevenlabs.DEFAULT_VOICE_ID,
            model="eleven_flash_v2_5",
        ),
        vad=silero.VAD.load(),
        max_tool_steps=3,
        user_away_timeout=None,
    )


def _tool_output_has_check_number(output: str) -> bool:
    parsed = _parse_tool_output(output)
    return isinstance(parsed, dict) and isinstance(parsed.get("check_number"), int)


def _tool_output_has_error(output: str) -> bool:
    parsed = _parse_tool_output(output)
    return isinstance(parsed, dict) and isinstance(parsed.get("error"), str)


def _parse_tool_output(output: str) -> Any:
    try:
        return json.loads(output)
    except json.JSONDecodeError:
        try:
            return ast.literal_eval(output)
        except (ValueError, SyntaxError):
            return None


async def _close_after_playout(
    ctx: JobContext,
    session: AgentSession,
    speech_handle: Any,
    reason: str,
) -> None:
    try:
        await speech_handle.wait_for_playout()
    finally:
        await session.aclose()
        ctx.shutdown(reason)


async def entrypoint(ctx: JobContext) -> None:
    load_dotenv()
    if pos_client.get_token() is None:
        await startup_auth()

    await ctx.connect()
    agent = SocialCoffeeAgent(ctx)
    session = _build_session()
    close_on_next_reply = False
    close_reason = "order complete"
    pos_failure_count = 0
    silence_reprompted = False
    silence_enabled = False
    session_closing = False
    agent_state = "initializing"
    user_state = "listening"
    silence_task: asyncio.Task[None] | None = None

    def cancel_silence_timer() -> None:
        nonlocal silence_task
        if silence_task is not None and not silence_task.done():
            silence_task.cancel()
        silence_task = None

    def can_arm_silence_timer() -> bool:
        return (
            silence_enabled
            and not session_closing
            and not close_on_next_reply
            and agent_state in {"idle", "listening"}
            and user_state == "listening"
        )

    async def silence_timeout() -> None:
        nonlocal silence_reprompted, silence_task, session_closing
        try:
            await asyncio.sleep(SILENCE_TIMEOUT_SECONDS)
            if not can_arm_silence_timer():
                return

            silence_task = None
            if not silence_reprompted:
                silence_reprompted = True
                logger.info("silence timeout; issuing one re-prompt")
                speech = session.say(SILENCE_REPROMPT, allow_interruptions=True)
                await speech.wait_for_playout()
                arm_silence_timer()
                return

            logger.info("second silence timeout; closing session")
            session_closing = True
            speech = session.say(GOODBYE, allow_interruptions=False)
            await _close_after_playout(ctx, session, speech, "silence timeout")
        except asyncio.CancelledError:
            raise

    def arm_silence_timer() -> None:
        nonlocal silence_task
        if not can_arm_silence_timer():
            return
        if silence_task is None or silence_task.done():
            silence_task = asyncio.create_task(silence_timeout())

    @session.on("function_tools_executed")
    def on_tools_executed(event: Any) -> None:
        nonlocal close_on_next_reply, close_reason, pos_failure_count
        for _, output in event.zipped():
            if output is not None and output.name == "place_order":
                if _tool_output_has_check_number(output.output):
                    close_on_next_reply = True
                    close_reason = "order complete"
                    cancel_silence_timer()
                    logger.info("place_order succeeded; session will close after confirmation")
                elif _tool_output_has_error(output.output):
                    pos_failure_count += 1
                    logger.info("place_order returned structured error count=%s", pos_failure_count)
                    if pos_failure_count >= 2:
                        close_on_next_reply = True
                        close_reason = "POS failure retry exhausted"

    @session.on("speech_created")
    def on_speech_created(event: Any) -> None:
        nonlocal close_on_next_reply, session_closing
        cancel_silence_timer()
        if close_on_next_reply and event.source == "generate_reply":
            session_closing = True
            close_on_next_reply = False
            asyncio.create_task(_close_after_playout(ctx, session, event.speech_handle, close_reason))

    @session.on("agent_state_changed")
    def on_agent_state_changed(event: Any) -> None:
        nonlocal agent_state
        agent_state = event.new_state
        if agent_state in {"thinking", "speaking"}:
            cancel_silence_timer()
        else:
            arm_silence_timer()

    @session.on("user_state_changed")
    def on_user_state_changed(event: Any) -> None:
        nonlocal user_state
        user_state = event.new_state
        if user_state == "speaking":
            cancel_silence_timer()
        else:
            arm_silence_timer()

    @session.on("user_input_transcribed")
    def on_user_input_transcribed(event: Any) -> None:
        nonlocal silence_reprompted
        if event.is_final and event.transcript.strip():
            silence_reprompted = False
        cancel_silence_timer()

    await session.start(agent, room=ctx.room)
    greeting = session.say(GREETING, allow_interruptions=False)
    await greeting.wait_for_playout()
    silence_enabled = True
    arm_silence_timer()


def prewarm(_: Any) -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(startup_auth())


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) == 1:
        sys.argv.append("dev")
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            prewarm_fnc=prewarm,
            ws_url=os.getenv("LIVEKIT_URL"),
            api_key=os.getenv("LIVEKIT_API_KEY"),
            api_secret=os.getenv("LIVEKIT_API_SECRET"),
        )
    )


if __name__ == "__main__":
    main()
