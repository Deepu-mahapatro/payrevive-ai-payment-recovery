"""One foreground command for the WSL Test workspace."""
import os
import signal
import subprocess
import sys
import time
from dotenv import load_dotenv


def main():
    load_dotenv(".env")
    os.environ["PAYREVIVE_PYTHON"] = sys.executable
    services = ["web"]
    if os.getenv("DATABASE_URL"):
        services.extend(["worker", "publisher"])
        if os.getenv("AUTOMATIC_TEST_RECOVERY_ENABLED","").lower()=="true":
            from app.features.payrevive_test_history import scope
            try:
                linked = scope()
            except Exception as exc:
                print(f"Test workspace unavailable ({type(exc).__name__}). Check the vault and Settings.")
                linked = False
            if linked:
                services.append("automatic")
            else:
                print("Automatic processor inactive. Link the matching Test owner in Settings, then restart.",flush=True)
    children={}
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    try:
        for service in services:
            children[service]=subprocess.Popen(["bash","start.sh",service], start_new_session=True)
        print("Started " + ", ".join(services) + ". Press Ctrl+C to stop.",flush=True)
        while True:
            for name, child in children.items():
                if child.poll() is not None:
                    raise SystemExit(f"{name} stopped with code {child.returncode}. Check the log above.")
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for child in children.values():
            if child.poll() is None:
                child.terminate()
        for child in children.values():
            try:
                child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__=="__main__":
    main()
