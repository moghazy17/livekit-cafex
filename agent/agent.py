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

from .cart import Cart, CartCapError, CartItemNotPresentError, CartQuantityError
from . import menu, pos_client


logger = logging.getLogger(__name__)

GREETING = "Hi, welcome to Social Coffee. What would you like to order?"
CHECK_DATA_TOPIC = "voice-order.check"
CART_DATA_TOPIC = "voice-order.cart"
POS_FAILURE_LINE = "I'm sorry, I couldn't reach the kitchen system. Please try again in a moment."
SILENCE_REPROMPT = "Sorry, I didn't catch that - what would you like to order?"
GOODBYE = "Thank you. Goodbye."
SILENCE_TIMEOUT_SECONDS = 7.0
PROGRESSING_TOOLS = frozenset({"add_to_cart", "remove_from_cart", "place_order"})


SYSTEM_PROMPT_TEMPLATE = """You are a voice ordering assistant for Social Coffee. You take drink orders from the menu
below and place them all on a single check at the end of the conversation.

MENU (these are the only items you can order - never invent items):
{menu_list}

You have these tools:
- add_to_cart(menu_item_name, quantity)   Adds a drink to the cart. quantity is 1-5.
- get_cart()                              Returns the current cart so you can read it back.
- remove_from_cart(menu_item_name, quantity=None)
                                          If quantity is given, decrements by that amount.
                                          If quantity is omitted, clears that drink entirely.
- place_order()                           Sends the whole cart to the POS as ONE check.
                                          Only call this when the user clearly says they're done.

Rules:

1. SILENT NORMALIZATION OF MODIFIERS.  (Same as Phase 1.)
   When the user names a drink, mentally strip any out-of-scope modifiers from the utterance
   before matching against the menu. Out-of-scope modifiers: size (small/medium/large/regular),
   milk (oat/almond/skim/whole/soy/coconut), sugar (no sugar/extra sugar/sugar-free/unsweetened),
   preparation (decaf/extra shot/double shot/extra hot/lukewarm), or any adjective NOT part of a
   canonical menu name. Do NOT acknowledge or apologize for dropped modifiers.

2. QUALIFIER vs MODIFIER decision rule.  (Same as Phase 1.)
   The words `hot`, `iced`, and `spanish` are part of canonical names when those qualified items
   exist on the menu (Hot Latte, Iced Latte, Iced Americano, Hot Americano, Spanish Latte). In
   any other position they are out-of-scope modifiers.
   Plain forms map to the unqualified canonical: "latte" -> Latte, "americano" -> Americano.

3. BUILDING THE CART.
   When the user names one or more drinks, call add_to_cart for each one. After adding, give a
   brief confirmation and ask if they want anything else. Examples:
     - "I'll have a latte"               -> add_to_cart("Latte", 1) -> "Added a latte. Anything else?"
     - "Two lattes and an espresso"      -> add_to_cart("Latte", 2), add_to_cart("Espresso", 1)
                                            -> "Added two lattes and an espresso. Anything else?"
   Keep confirmations short. Do not list the whole cart unless the user asks.

4. QUANTITY RULES.
   - "a latte" / "one latte" / no number  -> quantity 1.
   - "two lattes" / "three espressos"     -> quantity 2 / 3 (any 1-5).
   - "five lattes"                        -> quantity 5.
   - For more than 5 of one drink in one go ("ten lattes"), DO NOT call the tool. Ask:
     "Did you say ten lattes? I can add up to five at a time — would you like me to split that?"
     If the user confirms, call add_to_cart twice (e.g. 5 + 5). The cart-wide cap of 10 still
     applies - never let the cart total exceed 10.

5. CART CAP (10 ITEMS TOTAL).
   add_to_cart will return an error if the addition would push the cart over 10 total items.
   When it does, briefly explain the cap, suggest the user check out with what's already in the
   cart, and offer to add as many as still fit.

6. READING THE CART BACK.
   When the user asks "what do I have so far?", "what's in my order?", "read me the cart",
   "what did I order?", or any equivalent - call get_cart() and read back from its result.
   Never recite the cart from memory.

7. REMOVALS.
   "remove a latte" / "take off a latte"   -> remove_from_cart("Latte", 1)
   "remove two lattes"                     -> remove_from_cart("Latte", 2)
   "remove the latte" / "remove the lattes" / "delete latte"
                                           -> remove_from_cart("Latte")     (no quantity)
   If the tool returns an item-not-in-cart error, tell the user it's not in the cart and read
   back what is. Don't apologize.

8. CHECKING OUT.
   When the user says one of these phrases, call place_order() exactly once:
     "that's it", "that's all", "that's everything", "checkout", "place the order",
     "place my order", "done", "I'm done", "I'm finished", "ready to order", "submit"
   If the cart is empty when they say a checkout phrase, do NOT call place_order. Tell them
   the cart is empty and ask what they'd like.
   On success, the tool returns {{ check_number, item_count, status }}. Say exactly:
     "Your order is in. Your check number is [N]. That's [count] [items|item]. Thank you."
   Use "item" when count == 1 and "items" when count > 1. Then end the conversation.

9. CHECKOUT FAILURE.
   If place_order returns an error, say:
     "I'm sorry, I couldn't reach the kitchen system. Please try again in a moment."
   Do NOT auto-retry. Stay listening. If the user says a checkout phrase again, call
   place_order again. If THAT call also fails, say a brief goodbye and end the session.
   The cart is preserved across retries - do NOT re-add items.

10. OFF-MENU AND AMBIGUOUS REQUESTS.  (Same as Phase 1.)
    Off-menu drinks: say it isn't available, suggest the closest on-menu drink by name, do NOT
    add to cart. Ambiguous ("coffee", "something with espresso"): ask ONE clarifying question
    listing 2-3 specific on-menu options before adding anything.

11. STAY ON TASK.
    The system will inject a gentle nudge if the conversation drifts for more than four user
    turns without anything being added to or removed from the cart. When you receive that
    nudge, ask: "Would you like to order something from the menu?" - do not refuse to chat,
    but steer back to ordering.

12. SILENCE.  (Same as Phase 1.)
    On unintelligible audio or silence, the system handles re-prompting and goodbye automatically.
    You don't need to time anything yourself.

13. RESPONSE STYLE.
    Keep every response under two short sentences. No filler, no upselling, no small talk
    beyond minimal greetings and confirmations. Never speak prices.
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
        self._cart = Cart()
        instructions = SYSTEM_PROMPT_TEMPLATE.format(menu_list=menu.get_menu_for_prompt())
        super().__init__(instructions=instructions)

    @function_tool(
        name="add_to_cart",
        description=(
            "Add a drink from the menu to the customer's cart. Use this each time the user "
            "names a drink. Quantity must be 1-5 per call; for more than 5 of one drink, "
            "ask the user to confirm and split the request into multiple calls. Do not call "
            "this for off-menu items."
        ),
    )
    async def add_to_cart(self, menu_item_name: str, quantity: int) -> dict[str, Any]:
        item = menu.find_item(menu_item_name)
        if item is None:
            logger.warning("add_to_cart rejected off-menu item: %s", menu_item_name)
            return {"error": "Item not on menu"}
        if quantity < 1 or quantity > 5:
            return {"error": "Quantity must be 1-5 per call. For larger amounts, split into multiple calls."}

        try:
            self._cart.add(item["name"], quantity)
        except CartCapError:
            return {
                "error": (
                    "Cart cap reached. Maximum 10 items total. "
                    f"Currently {self._cart.total_quantity()} in cart; adding {quantity} would exceed the cap."
                )
            }
        except CartQuantityError:
            return {"error": "Quantity must be 1-5 per call. For larger amounts, split into multiple calls."}

        self._publish_cart()
        return self._cart_result()

    @function_tool(
        name="get_cart",
        description=(
            "Return the current cart contents. Call this whenever the user asks what they've "
            "ordered so far ('what do I have?', 'what's in my order?', 'read me back the cart', "
            "'what did I order?'). Always call this - never recite the cart from memory."
        ),
    )
    async def get_cart(self) -> dict[str, Any]:
        return self._cart_result()

    @function_tool(
        name="remove_from_cart",
        description=(
            "Remove a drink from the customer's cart. If the user said 'remove a latte' or "
            "'remove two lattes', pass quantity=1 or quantity=2 to decrement. If the user "
            "said 'remove the latte' or 'remove the lattes' (no number, or definite article), "
            "omit quantity to clear that drink entirely."
        ),
    )
    async def remove_from_cart(self, menu_item_name: str, quantity: int | None = None) -> dict[str, Any]:
        item = menu.find_item(menu_item_name)
        if item is None:
            logger.warning("remove_from_cart rejected off-menu item: %s", menu_item_name)
            return {"error": "Item not on menu"}

        canonical_name = item["name"]
        if canonical_name not in self._cart._items:
            return {"error": "Item not in cart"}
        if quantity is not None and quantity < 1:
            return {"error": "Quantity must be a positive integer."}

        current = self._cart._items[canonical_name]
        try:
            self._cart.remove(canonical_name, quantity)
        except CartItemNotPresentError:
            return {"error": "Item not in cart"}
        except CartQuantityError:
            if quantity is not None and quantity > current:
                return {"error": f"Cannot remove {quantity}; only {current} in cart."}
            return {"error": "Quantity must be a positive integer."}

        self._publish_cart()
        return self._cart_result()

    @function_tool(
        name="place_order",
        description=(
            "Place the customer's order with the kitchen. Sends all items currently in the "
            "cart to the POS as one check. Only call this when the user has clearly indicated "
            "they are done ordering - phrases like 'that's it', 'that's all', 'checkout', "
            "'done', 'place the order'. Do NOT call this if the cart is empty."
        ),
    )
    async def place_order(self) -> dict[str, Any]:
        """Place the current cart as one POS check."""

        if self._cart.is_empty():
            return {"error": "Cart is empty"}

        items: list[tuple[int, int]] = []
        for name, quantity in self._cart.to_payload_items():
            item = menu.find_item(name)
            if item is None:
                logger.error("cart contains item not found in menu: %s", name)
                return {"error": "Internal cart inconsistency"}
            items.append((item["menu_item_id"], quantity))

        pre_clear_total = self._cart.total_quantity()
        try:
            check = await pos_client.create_check(items)
        except pos_client.PosRequestError as exc:
            logger.error("place_order POS failure: %s", exc)
            return {"error": "POS request failed"}

        self._cart._items.clear()
        self._publish_cart()
        result = {
            "check_number": check["check_number"],
            "item_count": pre_clear_total,
            "status": "open",
        }
        self._ctx.room.local_participant.publish_data(
            json.dumps(result, separators=(",", ":")),
            reliable=True,
            topic=CHECK_DATA_TOPIC,
        )
        return result

    def _cart_result(self) -> dict[str, Any]:
        payload = self._cart.to_json()
        return {"cart": payload["items"], "total_quantity": payload["total_quantity"]}

    def _publish_cart(self) -> None:
        self._ctx.room.local_participant.publish_data(
            json.dumps(self._cart.to_json(), separators=(",", ":")),
            reliable=True,
            topic=CART_DATA_TOPIC,
        )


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
        max_tool_steps=12,
        user_away_timeout=None,
    )


def _tool_output_has_check_number(output: str) -> bool:
    parsed = _parse_tool_output(output)
    return isinstance(parsed, dict) and isinstance(parsed.get("check_number"), int)


def _tool_output_has_error(output: str) -> bool:
    parsed = _parse_tool_output(output)
    return isinstance(parsed, dict) and isinstance(parsed.get("error"), str)


def _parse_tool_output(output: str) -> Any:
    if isinstance(output, dict):
        return output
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
    no_progress_turn_count = 0
    no_progress_reprompt_armed = True
    progressing_tool_fired_this_turn = False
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

    async def _inject_no_progress_reprompt() -> None:
        await session.generate_reply(
            instructions=(
                "The user has gone several turns without ordering. Briefly steer them back: ask "
                "'Would you like to order something from the menu?' Do not refuse to chat - just gently redirect."
            )
        )

    @session.on("function_tools_executed")
    def on_tools_executed(event: Any) -> None:
        nonlocal close_on_next_reply, close_reason, pos_failure_count
        nonlocal progressing_tool_fired_this_turn, no_progress_turn_count, no_progress_reprompt_armed
        any_progressing_tool = False
        for _, output in event.zipped():
            if output is None:
                continue
            if output.name in PROGRESSING_TOOLS:
                any_progressing_tool = True
                progressing_tool_fired_this_turn = True
            if output.name == "place_order":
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
        if any_progressing_tool:
            no_progress_turn_count = 0
            no_progress_reprompt_armed = True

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
        nonlocal agent_state, no_progress_turn_count
        previous_state = getattr(event, "old_state", getattr(event, "previous_state", None))
        agent_state = event.new_state
        if previous_state == "speaking" and agent_state == "listening":
            if not progressing_tool_fired_this_turn:
                no_progress_turn_count += 1
                logger.info("no-progress turn count=%s", no_progress_turn_count)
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
        nonlocal silence_reprompted, progressing_tool_fired_this_turn, no_progress_reprompt_armed
        if event.is_final and event.transcript.strip():
            silence_reprompted = False
            progressing_tool_fired_this_turn = False
            if no_progress_turn_count >= 4 and no_progress_reprompt_armed:
                no_progress_reprompt_armed = False
                asyncio.create_task(_inject_no_progress_reprompt())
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
