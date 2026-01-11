#! py -3.12
import os, re, subprocess, sys, time
from datetime import datetime, timedelta
from tkinter import Tk, filedialog, messagebox

# ------------------------------------------------------------
# transcribe_audio_only_from_video.py
# GUI (Tkinter) + GPU Whisper + audio extraction only (fast)
# ------------------------------------------------------------

BASE_DIR = r"C:\Python_Transcription"
WHISPER_MODEL = "base"  # use tiny/small/medium for speed/accuracy balance

Tk().withdraw()

# === 1. Pick input video file ===
input_path = filedialog.askopenfilename(
    title="Select video file (audio will be extracted)",
    filetypes=[("Video Files", "*.mp4 *.mkv *.mov *.avi *.flv *.wmv")]
)
if not input_path:
    messagebox.showinfo("Cancelled", "No file selected.")
    sys.exit()

# === 2. Pick output folder ===
output_root = filedialog.askdirectory(title="Select output folder for transcription")
if not output_root:
    messagebox.showinfo("Cancelled", "No output folder selected.")
    sys.exit()

# === 3. Create subfolder with clean name + timestamp ===
raw_name = os.path.splitext(os.path.basename(input_path))[0]
clean_name = re.sub(r'\d{4}-\d{2}-\d{2}[_\s-]*\d{2}-\d{2}-\d{2}', '', raw_name).strip().rstrip('-_ ')
timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
base_name = f"{clean_name}_{timestamp}"

output_dir = os.path.join(output_root, base_name)
os.makedirs(output_dir, exist_ok=True)

# === Start timer ===
script_start = time.time()

# === 4. Extract audio from video (FAST) ===
wav_path = os.path.join(output_dir, "temp.wav")
print("\n🎧 Extracting 16 kHz mono audio (no video decode)...")
subprocess.run([
    "ffmpeg", "-hide_banner", "-loglevel", "error",
    "-y", "-i", input_path,
    "-vn",               # skip video entirely
    "-ac", "1",          # mono
    "-ar", "16000",      # 16 kHz
    wav_path
], shell=True)

# === 5. Run Whisper (GPU) ===
print(f"\n⏱️  Starting Whisper transcription on GPU (whisper-env)…")
whisper_start = time.time()
python_path = r"C:\Python_Transcription\whisper-env\Scripts\python.exe"

subprocess.run([
    python_path, "-m", "whisper", wav_path,
    "--model", WHISPER_MODEL,
    "--device", "cuda",
    "--output_dir", output_dir,
    "--output_format", "all",
    "--condition_on_previous_text", "False",   # ← prevents repetition chains
    "--temperature", "0",                      # ← removes randomness
    "--best_of", "5"                           # ← better beam selection
], shell=False)


whisper_elapsed = time.time() - whisper_start
print(f"✅ Whisper finished in {timedelta(seconds=int(whisper_elapsed))}")

# === 6. Clean up unnecessary formats ===
for ext in ("vtt", "tsv", "json"):
    for f in os.listdir(output_dir):
        if f.endswith(ext):
            os.remove(os.path.join(output_dir, f))

# === 7. Parse SRT → timestamped text file ===
srt_path = next((os.path.join(output_dir, f)
                 for f in os.listdir(output_dir) if f.endswith(".srt")), "")
if not srt_path:
    messagebox.showerror("Error", "No .srt file found — Whisper may have failed.")
    sys.exit()

lines = open(srt_path, encoding="utf-8").read().splitlines()
entries, ts, buf = [], "", []
for line in lines:
    if re.match(r"^\d+$", line):
        continue
    elif "-->" in line:
        ts = line.split(" --> ")[0].split(",")[0]
    elif not line.strip():
        if ts and buf:
            entries.append(f"[{ts}] {' '.join(buf)}")
        ts, buf = "", []
    else:
        buf.append(line.strip())
        
if ts and buf:
    entries.append(f"[{ts}] {' '.join(buf)}")

# --- Remove near-duplicate consecutive lines ---
deduped = []
for line in entries:
    # Compare text portions only (ignore timestamps)
    if not deduped or deduped[-1].split('] ', 1)[1] != line.split('] ', 1)[1]:
        deduped.append(line)
entries = deduped
# --- End deduplication ---

# === Write transcript file ===
txt_path = os.path.join(output_dir, f"{os.path.splitext(os.path.basename(input_path))[0]}.txt")
with open(txt_path, "w", encoding="utf-8") as f:
    f.write("\n".join(entries))

    
    

# === 8. Delete temporary audio ===
if os.path.exists(wav_path):
    os.remove(wav_path)

# === 9. Display results ===
total_elapsed = time.time() - script_start
msg = (
    f"✅ Complete!\n\nSaved in:\n{output_dir}\n\n"
    f"- {os.path.basename(txt_path)}\n"
    f"- {os.path.basename(srt_path)}\n\n"
    f"⏱️ Whisper: {timedelta(seconds=int(whisper_elapsed))}\n"
    f"🕒 Total:   {timedelta(seconds=int(total_elapsed))}"
)
print(msg)
messagebox.showinfo("Complete", msg)
os.startfile(output_dir)
