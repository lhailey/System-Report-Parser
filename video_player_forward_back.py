import os, subprocess, sys, html, webbrowser
from datetime import datetime
from tkinter import Tk, filedialog, messagebox

# === Pick File ===
Tk().withdraw()
input_path = filedialog.askopenfilename(
    title="Select video file",
    filetypes=[("Media Files", "*.mp4 *.mkv *.mov *.avi *.mp3 *.aac *.wav")]
)
if not input_path:
    messagebox.showinfo("Cancelled", "No file selected.")
    sys.exit()

output_root = filedialog.askdirectory(title="Select output folder")
if not output_root:
    messagebox.showinfo("Cancelled", "No output folder selected.")
    sys.exit()

# === Output Folder ===
raw_name = os.path.splitext(os.path.basename(input_path))[0]
timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
output_dir = os.path.join(output_root, f"{raw_name}_{timestamp}")
os.makedirs(output_dir, exist_ok=True)

# === Copy Original Video ===
video_out = os.path.join(output_dir, os.path.basename(input_path))
subprocess.run(["ffmpeg", "-y", "-i", input_path, "-c", "copy", video_out])

html_file = os.path.join(output_dir, "video_player.html")
video_rel = os.path.basename(video_out)

# === HTML Template (all braces escaped) ===
template = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Video Player – {html.escape(os.path.basename(input_path))}</title>

<style>
body {{
  margin: 0;
  background: #111;
  overflow: hidden;
  font-family: Arial, sans-serif;
}}
#video-container {{
  position: fixed;
  top: 0; left: 0;
  width: 100vw;
  height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
}}
video {{
  width: 90%;
  max-height: 90%;
  border-radius: 10px;
}}
#controls {{
  position: absolute;
  top: 10px;
  left: 10px;
  z-index: 50;
  background: rgba(0,0,0,0.65);
  padding: 8px 10px;
  border-radius: 10px;
}}
button {{
  margin: 2px;
  padding: 3px 6px;
  font-size: 14px;
  background: none;
  border: 1px solid #ccc;
  border-radius: 4px;
  color: white;
  cursor: pointer;
}}
button:hover {{
  background: rgba(255,255,255,0.2);
}}
</style>

<script>
window.addEventListener('DOMContentLoaded', () => {{
  const video = document.getElementById('video');
  const speeds = [1.0,2.0,3.0,4.0,5.0, 6.0,7.0,8.0,9.0];
  const box = document.getElementById('controls');

  // Playback buttons
  speeds.forEach(spd => {{
    const b = document.createElement('button');
    b.textContent = spd + 'x';
    b.onclick = () => {{ video.playbackRate = spd; }};
    box.appendChild(b);
  }});

  // Forward / Back Buttons
  const skipBox = document.createElement('div');
  skipBox.style.marginTop = "8px";

  const back10 = document.createElement('button');
  back10.textContent = "-10s";
  back10.onclick = () => {{ video.currentTime -= 10; }};

  const fwd10 = document.createElement('button');
  fwd10.textContent = "+10s";
  fwd10.onclick = () => {{ video.currentTime += 10; }};

  const back30 = document.createElement('button');
  back30.textContent = "-30s";
  back30.onclick = () => {{ video.currentTime -= 30; }};

  const fwd30 = document.createElement('button');
  fwd30.textContent = "+30s";
  fwd30.onclick = () => {{ video.currentTime += 30; }};

  skipBox.appendChild(back10);
  skipBox.appendChild(fwd10);
  skipBox.appendChild(back30);
  skipBox.appendChild(fwd30);

  box.appendChild(document.createElement("br"));
  box.appendChild(skipBox);
}});
</script>

</head>
<body>
<div id="video-container">
  <div id="controls"></div>
  <video id="video" controls>
    <source src="{video_rel}">
  </video>
</div>
</body>
</html>
"""

with open(html_file, "w", encoding="utf-8") as f:
    f.write(template)

messagebox.showinfo("Complete", f"Video player saved at:\n\n{html_file}")
webbrowser.open(html_file)
