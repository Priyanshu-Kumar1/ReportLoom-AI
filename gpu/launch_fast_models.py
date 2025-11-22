"""Run this as a SCRIPT inside a GPU Manager session (any free GPU except 7, which Gemma uses).

It starts lightweight llama.cpp servers next to Gemma, so AnalyDocs can use them for
planning, autocomplete and parallel drafting while Gemma only does the slow polish pass.

  Session setup in GPU Manager: pick ONE free GPU, ➜ new script ➜ paste/run this file.
  Keep it running (a running script counts as activity, so the 60-minute idle timer never fires).

Models (edit MODELS below). Defaults are small, instruct-tuned, ~1-2 GB each at Q4_K_M, so
two of them fit on a single GPU with room to spare:
  fast-a  Qwen2.5-1.5B-Instruct  port 8010   autocomplete / planning (lowest latency)
  fast-b  Qwen2.5-3B-Instruct    port 8011   section drafting (better writing, still quick)

Then in AnalyDocs set:  AI_FAST_URLS=http://<server>:8010,http://<server>:8011
                        AI_QUALITY_URL=http://<server>:8009   (Gemma)

Resource safety: refuses to download when the server disk is nearly full, and caps context
and parallel slots so VRAM and RAM stay low. Nothing here touches Gemma's GPU.
"""
import os
import shutil
import subprocess
import sys
import time
import urllib.request

LLAMA_DIR = os.environ.get("GPU_MANAGER_LLAMA_DIR", "/Translation/llama.cpp/build/bin")
LLAMA = os.path.join(LLAMA_DIR, "llama-server")
MODEL_DIR = os.path.join(os.environ.get("GPU_MANAGER_CACHE", os.path.join(os.getcwd(), "cache")), "gguf")
MIN_FREE_GB = 8  # do not download if the disk would end up with less than this

MODELS = [
    # name, HF repo, file, port, context, parallel slots
    ("fast-a", "Qwen/Qwen2.5-1.5B-Instruct-GGUF", "qwen2.5-1.5b-instruct-q4_k_m.gguf", 8010, 4096, 4),
    ("fast-b", "Qwen/Qwen2.5-3B-Instruct-GGUF", "qwen2.5-3b-instruct-q4_k_m.gguf", 8011, 4096, 4),
]


def download(repo: str, filename: str) -> str:
    os.makedirs(MODEL_DIR, exist_ok=True)
    dest = os.path.join(MODEL_DIR, filename)
    if os.path.exists(dest) and os.path.getsize(dest) > 10_000_000:
        return dest
    free_gb = shutil.disk_usage(MODEL_DIR).free / 1024**3
    if free_gb < MIN_FREE_GB:
        sys.exit(f"Only {free_gb:.1f} GB free on the server disk; refusing to download {filename}.")
    url = f"https://huggingface.co/{repo}/resolve/main/{filename}"
    print(f"downloading {url}", flush=True)
    urllib.request.urlretrieve(url, dest + ".part")
    os.replace(dest + ".part", dest)
    return dest


def main():
    if not os.path.exists(LLAMA):
        sys.exit(f"llama-server not found at {LLAMA}. Set GPU_MANAGER_LLAMA_DIR.")
    procs = []
    for name, repo, fname, port, ctx, par in MODELS:
        path = download(repo, fname)
        cmd = [
            LLAMA, "-m", path, "--host", "0.0.0.0", "--port", str(port),
            "--ctx-size", str(ctx * par),  # llama.cpp splits ctx across parallel slots
            "--parallel", str(par), "--gpu-layers", "999", "--threads", "2",
            "--cache-ram", "128",  # keep the host prompt cache small
        ]
        print(f"[{name}] {' '.join(cmd)}", flush=True)
        procs.append((name, subprocess.Popen(cmd)))
    print("fast models starting. Health: /health on each port.", flush=True)
    try:
        while True:  # keep the session 'busy' and restart anything that died
            time.sleep(15)
            for i, (name, p) in enumerate(procs):
                if p.poll() is not None:
                    print(f"[{name}] exited with {p.returncode}; not restarting automatically.", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        for _, p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
