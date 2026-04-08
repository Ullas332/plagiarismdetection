import json
import traceback
import os
import sys
from pathlib import Path

from config import validate_keys
from core_pipeline import evaluate_assignment

if getattr(sys, "frozen", False):
    os.chdir(os.path.dirname(sys.executable))


def fetch_submissions(course_id, coursework_id):
    # Placeholder – real Google Classroom logic later
    return []


def download_file(file_id, file_name):
    os.makedirs("classroom_submissions", exist_ok=True)
    return str(Path("classroom_submissions") / file_name)


if __name__ == "__main__":
    try:
        print("🚀 Starting CLASSROOM evaluation")

        config = validate_keys()
        course_id = config.get("COURSE_ID")
        coursework_id = config.get("COURSEWORK_ID")

        if not course_id or not coursework_id:
            raise RuntimeError("COURSE_ID or COURSEWORK_ID missing")

        os.makedirs("results", exist_ok=True)

        reports = []

        for sub in fetch_submissions(course_id, coursework_id):
            local_file = download_file(sub["file_id"], sub["file_name"])
            reports.append(
                evaluate_assignment(local_file, sub["student_id"])
            )

        with open("results/result_classroom.json", "w", encoding="utf-8") as f:
            json.dump(reports, f, indent=2)

        print("✅ Classroom evaluation completed")
        print("📄 Output saved to results/result_classroom.json")

    except Exception as e:
        print("❌ ERROR OCCURRED")
        print(str(e))
        with open("error.log", "w") as f:
            traceback.print_exc(file=f)

    finally:
        input("🔒 Press ENTER to close...")
