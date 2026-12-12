# PiPal

PiPal uses Gemini to explain math and answer follow-up questions in the current chat session.
Completed conversations are stored on the PiPal server in a local SQLite file.
History is linked to the browser on this app address. Hosting the app with
persistent history requires a persistent filesystem.

Use the microphone icon in the chat box. When finished speaking, press
Enter or click the recording's send button. Gemini transcribes the recording. PiPal saves
the transcript and reply in chat history without saving the recording there.
Use **Listen** on a completed reply to hear it in a voice available on your
device. Microphone access requires HTTPS on the hosted app or localhost.
Voice uses the same Gemini secret as text chat. No FFmpeg setup is needed.

## Local setup (PowerShell)

Run these commands in the project folder with Python 3.13 installed.

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe -m streamlit run app.py

Copy .streamlit/secrets.toml.example to .streamlit/secrets.toml and set
GEMINI_API_KEY in the private copy. Keep that file out of Git.

## Public deployment

Connect a GitHub repository containing the project to
[Streamlit Community Cloud](https://share.streamlit.io/) and choose
`app.py` as the entrypoint. Set `GEMINI_API_KEY` in the app's Secrets
settings. Leave `.streamlit/secrets.toml` and the local chat database out
of the repository.
