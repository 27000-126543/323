import sys
import os
import traceback

sys.path.insert(0, r"d:\新项目\323")
os.chdir(r"d:\新项目\323")

out_path = r"d:\新项目\323\import_result.txt"

with open(out_path, "w", encoding="utf-8") as f:
    f.write(f"CWD: {os.getcwd()}\n")
    f.write(f"PATH0: {sys.path[0]}\n")

try:
    from app.main import app
    with open(out_path, "a", encoding="utf-8") as f:
        f.write("IMPORT OK")
except Exception as e:
    with open(out_path, "a", encoding="utf-8") as f:
        f.write(f"ERROR: {e}\n\n")
        traceback.print_exc(file=f)
