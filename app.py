from pathlib import Path
from queue import Empty, Queue
import re
from sqlite3 import Error as HistoryError
from threading import Thread
from uuid import uuid4

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from chatbot import ChatError, make_message, stream_reply, transcribe_voice
from history import list_chats, load_turns, prepare_history, save_turn

st.set_page_config(page_title="PiPal · Math tutor", page_icon="π", layout="wide", initial_sidebar_state="auto")
st.html(Path(__file__).with_name("style.css"))
browser_identity = st.components.v2.component(
    "pipal_browser_identity",
    js="""
    export default function({data, setStateValue}) {
        if (data) return;
        const key = "pipal.browser";
        const fallbackId = () => {
            if (globalThis.crypto?.randomUUID) {
                return globalThis.crypto.randomUUID().replaceAll("-", "");
            }
            const bytes = new Uint8Array(16);
            crypto.getRandomValues(bytes);
            return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
        };
        let id = "";
        try {
            id = window.localStorage.getItem(key) || "";
        } catch {}
        if (!/^[0-9a-f]{32}$/.test(id)) {
            id = fallbackId();
            try {
                window.localStorage.setItem(key, id);
            } catch {}
        }
        setStateValue("id", id);
    }
    """,
)
chat_scroll = st.components.v2.component(
    "pipal_chat_scroll",
    js=Path(__file__).with_name("chat_scroll.js").read_text(encoding="utf-8"),
)
listen = st.components.v2.component(
    "pipal_listen",
    html='<button type="button">Listen</button> <small role="status"></small>',
    js=Path(__file__).with_name("listen.js").read_text(encoding="utf-8"),
    css="button { font: inherit; font-size: .8rem; color: #216653; background: transparent; "
        "border: 1px solid #cbd8ce; border-radius: .5rem; padding: .2rem .5rem; cursor: pointer; }",
)
with st.container(key="browser_identity"):
    identity = browser_identity(
        key="pipal_identity", data=st.session_state.get("browser_id"), on_id_change=lambda: None
    )

if "browser_id" not in st.session_state:
    browser_id = identity.get("id")
    if not isinstance(browser_id, str) or not re.fullmatch(r"[0-9a-f]{32}", browser_id):
        st.stop()
    prepare_history()
    st.session_state.browser_id = browser_id
    st.session_state.chat_states = {}


def select_chat(chat_id):
    st.session_state.chat_id = chat_id
    st.query_params.chat = chat_id
    if chat_id not in st.session_state.chat_states:
        st.session_state.chat_states[chat_id] = {
            "turns": load_turns(st.session_state.browser_id, chat_id),
            "waiting": [],
            "active": None,
        }


saved_chats = list_chats(st.session_state.browser_id)
if "chat_id" not in st.session_state:
    requested_chat = st.query_params.get("chat", "")
    if not re.fullmatch(r"[0-9a-f]{32}", requested_chat):
        requested_chat = saved_chats[0][0] if saved_chats else uuid4().hex
    select_chat(requested_chat)

def new_chat():
    select_chat(uuid4().hex)


with st.sidebar:
    st.html('<div class="sidebar-brand"><span class="logo" aria-hidden="true">π</span>PiPal</div>')
    st.button("New chat", key="sidebar_new", icon=":material/add:", width="stretch", on_click=new_chat)
    with st.container(key="history_list", gap="small"):
        st.html('<h2 class="history-label">Chat history</h2>')
        if not saved_chats:
            st.caption("Your saved chats will appear here.")
        for chat_id, first_question in saved_chats:
            title = " ".join(first_question.split())
            if len(title) > 52:
                title = title[:51] + "…"
            st.button(
                title,
                key=f"open_{chat_id}",
                type="primary" if chat_id == st.session_state.chat_id else "secondary",
                width="stretch",
                help=first_question,
                on_click=select_chat,
                args=(chat_id,),
            )

with st.container(key="chat_header", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
    st.html('<div class="identity">PiPal <span>Math tutor</span></div>', width="content")
    st.button("New chat", key="new_chat", icon=":material/add:", on_click=new_chat)


def submit():
    message = st.session_state.question
    if message is None:
        return
    question = message.text.strip()
    chat_id = st.session_state.chat_id
    chat = st.session_state.chat_states[chat_id]
    if message.audio is not None:
        chat["waiting"].append((message.audio.getvalue(), question))
        return
    if not question:
        return
    if (
        not chat["turns"]
        and not chat["active"]
        and not chat["waiting"]
        and question.lower().rstrip(".!") in {"yes", "yeah", "sure", "ok", "okay", "hi", "hello"}
    ):
        turn = (question, "Send me a maths question. For example, try solving $x^2 - 5x + 6 = 0$.", True, "en")
        save_turn(st.session_state.browser_id, chat_id, turn)
        chat["turns"].append(turn)
        return
    chat["waiting"].append(question)


def generate_reply(api_key, history, browser_id, chat_id, incoming, updates):
    """Send updates to the Streamlit session without calling Streamlit in this thread."""
    chunks = []
    question = incoming if isinstance(incoming, str) else "Voice question"
    language = ""
    try:
        if isinstance(incoming, tuple):
            audio, typed_text = incoming
            question, language = transcribe_voice(api_key, audio)
            if typed_text:
                question = f"{typed_text}\n\n{question}"
            updates.put(("transcript", question, language))
        for chunk in stream_reply(api_key, history, question, language):
            chunks.append(chunk)
            updates.put(chunk)
    except ChatError as error:
        answer, succeeded = str(error), False
    except Exception:
        answer, succeeded = "PiPal couldn't finish that reply. Please try again.", False
    else:
        answer, succeeded = "".join(chunks), True
    try:
        save_turn(browser_id, chat_id, (question, answer, succeeded, language))
    except HistoryError:
        answer, succeeded = "PiPal couldn't save that reply. Please try again.", False
    updates.put((None if succeeded else answer, succeeded))


def start_next_reply(chat_id, chat):
    if chat["active"] or not chat["waiting"]:
        return
    try:
        api_key = st.secrets.get("GEMINI_API_KEY", "").strip()
    except StreamlitSecretNotFoundError:
        api_key = ""

    history = [
        message
        for earlier_question, answer, succeeded, _ in chat["turns"]
        if succeeded
        for message in (make_message("user", earlier_question), make_message("model", answer))
    ]
    question = chat["waiting"].pop(0)
    updates = Queue()
    chat["active"] = {
        "question": question if isinstance(question, str) else "Transcribing voice question…",
        "language": "",
        "answer": "",
        "updates": updates,
    }
    Thread(
        target=generate_reply,
        args=(api_key, history, st.session_state.browser_id, chat_id, question, updates),
        daemon=True,
    ).start()


def collect_reply_updates(chat):
    active = chat["active"]
    if not active:
        return False
    while True:
        try:
            update = active["updates"].get_nowait()
        except Empty:
            return False
        if isinstance(update, str):
            active["answer"] += update
            return False
        if len(update) == 3:
            _, active["question"], active["language"] = update
            return True
        error, succeeded = update
        question = active["question"]
        if question == "Transcribing voice question…":
            question = "Voice question"
        chat["turns"].append((question, active["answer"] if succeeded else error, succeeded, active["language"]))
        chat["active"] = None
        return True


chat_states = st.session_state.chat_states
selected_chat_id = st.session_state.chat_id
start_next_reply(selected_chat_id, chat_states[selected_chat_id])
polling = any(chat["active"] for chat in chat_states.values())
with st.container(key="chat_scroll"):
    chat_scroll(key="pipal_scroll", data=selected_chat_id)

@st.fragment(run_every=0.1)
def update_replies(show_reply):
    current = chat_states[selected_chat_id]
    completed = []
    for chat_id, chat in chat_states.items():
        if collect_reply_updates(chat):
            completed.append(chat_id)
    if show_reply:
        if current["active"]:
            st.markdown(current["active"]["answer"] or "*Working on your reply…*")
        else:
            st.markdown(current["turns"][-1][1])
    if completed:
        for chat_id in completed:
            start_next_reply(chat_id, chat_states[chat_id])
        st.rerun()


def render_conversation(chat):
    active = chat["active"]
    visible_turns = [(question, answer, language) for question, answer, _, language in chat["turns"]]
    if active:
        visible_turns.append((active["question"], None, active["language"]))
    with st.container(key="conversation", height=420, border=False, autoscroll=False):
        if not visible_turns:
            st.html("""
            <div class="welcome">
              <span class="welcome-logo" aria-hidden="true">π</span>
              <h1>What maths problem are we solving?</h1>
              <p>Share a problem or ask about a step that’s confusing you.</p>
              <div class="example">Try asking <span>Solve x² − 5x + 6 = 0</span></div>
            </div>
            """)

        for index, (question, answer, language) in enumerate(visible_turns):
            with st.container(key=f"student_{index}"):
                st.html('<span class="speaker-label">You</span>')
                st.text(question)
            with st.container(key=f"assistant_{index}"):
                label_classes = "speaker-label live-reply" if answer is None else "speaker-label"
                st.html(f'<span class="{label_classes}">PiPal</span>')
                if answer is None:
                    update_replies(show_reply=True)
                else:
                    st.markdown(answer)
                    listen(key=f"listen_{selected_chat_id}_{index}", data={"language": language, "index": index})

        queued = len(chat["waiting"])
        if queued:
            st.caption("1 question queued" if queued == 1 else f"{queued} questions queued")


current_chat = chat_states[selected_chat_id]
render_conversation(current_chat)
with st.container(key="composer"):
    st.chat_input("Ask a math question…", key="question", accept_audio=True, on_submit=submit)

if polling and not current_chat["active"]:
    with st.container(key="reply_updates"):
        update_replies(show_reply=False)
