import ast
import subprocess
import sys
import shutil
from pathlib import Path
import importlib.util

FILES = [
    "core_pipeline.py",
    "main_local.py",
    "main_classroom.py",
    "config.py"
]

IMPORT_MAP = {
    "numpy": "numpy",
    "sklearn": "scikit-learn",
    "requests": "requests",
    "PIL": "pillow",
    "pdfplumber": "pdfplumber",
    "docx": "python-docx",
    "PyInstaller": "pyinstaller",
    "sentence_transformers": "sentence-transformers",
    "torch": "torch",
    "pdfplumber": "pdfplumber",
    "docx": "python-docx",
    "pytesseract": "pytesseract",
    "PIL": "pillow",
    "pymongo": "pymongo"
}   

def extract_imports(file):
    imports = set()
    with open(file, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                imports.add(n.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module.split(".")[0])
    return imports

def is_installed(m):
    return importlib.util.find_spec(m) is not None

def run(cmd):
    subprocess.check_call(cmd)

if __name__ == "__main__":
    try:
        detected = set()
        for f in FILES:
            if Path(f).exists():
                detected |= extract_imports(f)

        for imp in detected:
            pkg = IMPORT_MAP.get(imp, imp)
            if not is_installed(imp):
                print(f"📥 Installing {pkg}")
                run([sys.executable, "-m", "pip", "install", pkg])

        for d in ["build", "dist"]:
            if Path(d).exists():
                shutil.rmtree(d)

        run([sys.executable, "-m", "PyInstaller",
             "--onefile", "--console",
             "--name", "local_evaluator", "main_local.py"])

        run([sys.executable, "-m", "PyInstaller",
             "--onefile", "--console",
             "--name", "classroom_evaluator", "main_classroom.py"])

        print("✅ EXEs built in dist/")

    except Exception as e:
        print("❌ BUILD FAILED")
        print(e)

    finally:
        input("🔒 Press ENTER to close...")
