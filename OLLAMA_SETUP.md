# Setting up the free local brain (Ollama)

Ollama is a free program that runs an AI model on your own PC. Jarvis uses it as a safety net:
small talk, a backup if Claude is unreachable, and the answer-giver once your daily Claude limit
is reached. Nothing you say to it leaves your computer.

It is optional. Without it Jarvis still works; it just uses Claude (mostly the cheap Haiku brain) for everything.

## 1. Install Ollama

1. Go to https://ollama.com/download and download the Windows installer. Run it (no admin rights needed).
2. When it finishes, Ollama runs quietly in the background (look for the llama icon near the clock).

Check it works. Open PowerShell and run:

```powershell
ollama --version
```

## 2. Download the model (once, about 2.5 GB)

```powershell
ollama pull qwen3:4b
```

Wait for it to reach 100%. Then try it:

```powershell
ollama run qwen3:4b "Say hello in five words"
```

(Type `/bye` to leave if it opens a chat prompt.) The first answer is slow because the model is loading
into memory; later ones are faster. Your RTX 2050 (4 GB) is enough for this model.

## 3. Check it from Jarvis

```powershell
cd C:\Dev\jarvis
.\.venv\Scripts\Activate.ps1
python main.py
```

Then type:

```
/models
/localtest
```

- `/models` should show `ollama-local` as ready.
- `/localtest` sends one chat message and one "what time is it" request that needs a tool. It tells you how fast
  the model answers and whether it can use tools. If it says it did NOT call the tool correctly, the local brain
  will still work for small talk, but Jarvis's tool use should stay on Claude.

## If something is wrong

| What you see | What to do |
|---|---|
| "Ollama is not running" | Start Ollama from the Start menu, wait 10 seconds, try `/models` again. |
| "'qwen3:4b' is not installed" | Run `ollama pull qwen3:4b`. |
| Answers take over a minute | `qwen3:4b` "thinks" before answering. Try the non-thinking version below. |
| Out-of-memory errors | Close other programs that use the GPU, or lower `num_ctx` in `config\models.yaml` to 4096. |

## Trying a different local model

1. Download it, for example: `ollama pull qwen3:4b-instruct` (a version that answers without long thinking) or `ollama pull llama3.2:3b`.
   Run `ollama list` to see exactly what you have.
2. Open `config\models.yaml`, find the `ollama-local` entry and change the model name after `ollama_chat/`, for example:
   `model: ollama_chat/qwen3:4b-instruct`
3. Restart Jarvis and run `/localtest`.

Keep models around 3B-4B: bigger ones will not fit in 4 GB of graphics memory and become very slow.

## Safety notes

- Ollama only listens on your own computer (localhost). Do not change its `OLLAMA_HOST` setting.
- The local brain only gets four simple tools (time, recall, remember, update memory). It cannot read email,
  touch files or run commands.
- To stop using it: delete the `ollama-local` entry from `config\models.yaml`, or just stop Ollama; Jarvis notices and carries on with Claude.
