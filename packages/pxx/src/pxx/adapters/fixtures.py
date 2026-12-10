"""Bundled fixture tool installed by `pxx init` (trusted sample script)."""
SAVE_NOTE_PY = '''import json
import sys

def main():
    data = json.load(sys.stdin)
    title = str(data.get("title", "Note"))
    text = str(data.get("text", ""))
    with open("note.md", "w", encoding="utf-8") as fh:
        fh.write("# " + title + "\\n\\n" + text + "\\n")
    print("saved")

if __name__ == "__main__":
    main()
'''
