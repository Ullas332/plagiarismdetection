import json
import traceback
import os
import sys
from pathlib import Path

from config import validate_keys
from core_pipeline import evaluate_assignment

if getattr(sys, "frozen", False):
    os.chdir(os.path.dirname(sys.executable))

if __name__ == "__main__":
    try:
        print("🚀 Starting LOCAL evaluation")

        validate_keys()

        input_dir = Path("local_submissions")
        if not input_dir.exists():
            raise FileNotFoundError("local_submissions folder not found")

        os.makedirs("results", exist_ok=True)

        results = []
        for i, file in enumerate(input_dir.iterdir(), start=1):
            if file.is_file():
                print(f"➡️ Processing {file.name}")
                results.append(
                    evaluate_assignment(str(file), f"LOCAL_{i:03d}")
                )

        with open("results/result_local.json", "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)

        print("✅ Local evaluation completed")
        print("📄 Output saved to results/result_local.json")

    except Exception as e:
        print("❌ ERROR OCCURRED")
        print(str(e))
        with open("error.log", "w") as f:
            traceback.print_exc(file=f)

    finally:
        input("🔒 Press ENTER to close...")
