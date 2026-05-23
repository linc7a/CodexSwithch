import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import ctypes
from pathlib import Path
from urllib.parse import urlparse


CONFIG_FILE_NAME = "config.toml"
AUTH_FILE_NAME = "auth.json"
APP_NAME = "CodexSwitch"

BG = "#07111f"
SHELL_BG = "#0b1524"
SURFACE_BG = "#101c2e"
SURFACE_ALT_BG = "#132238"
FIELD_BG = "#0d1828"
TEXT_MAIN = "#f6fbff"
TEXT_MUTED = "#8ea6c1"
TEXT_LABEL = "#8fb5dc"
ACCENT = "#74f7ff"
SOFT_LINE = "#1d3048"
CARD_SHADOW = "#050b14"


def user_home():
    if sys.platform.startswith("win") and os.environ.get("USERPROFILE"):
        return Path(os.environ["USERPROFILE"])
    return Path.home()


def app_data_dir():
    if sys.platform.startswith("win") and os.environ.get("APPDATA"):
        base = Path(os.environ["APPDATA"])
    else:
        base = user_home() / ".config"
    folder = base / APP_NAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def store_file():
    return app_data_dir() / "profiles.json"


def app_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_path(relative_path):
    base = Path(getattr(sys, "_MEIPASS", app_dir()))
    return base / relative_path


def app_icon_path():
    return resource_path(Path("assets") / "CodexSwitch.ico")


def app_icon_png_path():
    return resource_path(Path("assets") / "CodexSwitch-32.png")


def default_codex_folder():
    home_codex = user_home() / ".codex"
    if folder_has_config(home_codex):
        return home_codex

    local_folder = app_dir()
    if folder_has_config(local_folder):
        return local_folder

    return home_codex


def folder_has_config(folder):
    folder = Path(str(folder)).expanduser()
    return (folder / CONFIG_FILE_NAME).is_file() and (folder / AUTH_FILE_NAME).is_file()


def location_message(folder):
    folder = Path(str(folder)).expanduser()
    config_path = folder / CONFIG_FILE_NAME
    auth_path = folder / AUTH_FILE_NAME
    if folder_has_config(folder):
        return True, f"已找到：{config_path} 和 {auth_path}"
    return False, f"未同时找到 config.toml 和 auth.json：{folder}"


def read_current_config(folder):
    folder = Path(str(folder)).expanduser()
    auth_path = folder / AUTH_FILE_NAME
    config_path = folder / CONFIG_FILE_NAME
    api_key = ""
    base_url = ""

    try:
        data = json.loads(auth_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            api_key = str(data.get("OPENAI_API_KEY", "")).strip()
    except (OSError, json.JSONDecodeError):
        api_key = ""

    try:
        text = config_path.read_text(encoding="utf-8")
        match = re.search(r'(?m)^\s*base_url\s*=\s*(["\'])(.*?)\1', text)
        if match:
            base_url = normalize_url(match.group(2))
    except OSError:
        base_url = ""

    return base_url, api_key


def load_store():
    path = store_file()
    if not path.exists():
        return {"folder": str(default_codex_folder()), "profiles": []}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"folder": str(default_codex_folder()), "profiles": []}

    if isinstance(data, list):
        return {"folder": str(default_codex_folder()), "profiles": sanitize_profiles(data)}

    if not isinstance(data, dict):
        return {"folder": str(default_codex_folder()), "profiles": []}

    return {
        "folder": str(data.get("folder") or default_codex_folder()),
        "profiles": sanitize_profiles(data.get("profiles", [])),
    }


def save_store(store):
    store_file().write_text(
        json.dumps(store, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def sanitize_profiles(value):
    if not isinstance(value, list):
        return []

    profiles = []
    for item in value:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        url = normalize_url(item.get("url", ""))
        key = str(item.get("key", "")).strip()
        if not name or not url or not key:
            continue
        models = item.get("models", [])
        if not isinstance(models, list):
            models = []
        profiles.append(
            {
                "name": name,
                "url": url,
                "key": key,
                "models": [str(model) for model in models],
            }
        )
    return profiles


def normalize_url(url):
    return str(url).strip().rstrip("/")


def fetch_models(base_url, api_key):
    base_url = normalize_url(base_url)
    api_key = str(api_key).strip()
    if not base_url or not api_key:
        raise RuntimeError("请填写 URL 和 Key。")

    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise RuntimeError("URL 格式不正确，请填写完整地址，例如 https://api.example.com/v1")

    errors = []
    candidates = [base_url]
    if not base_url.endswith("/v1"):
        candidates.append(base_url + "/v1")

    for candidate in candidates:
        models_url = candidate.rstrip("/") + "/models"
        try:
            payload = request_models_payload(models_url, api_key)
        except RuntimeError as exc:
            errors.append(str(exc))
            continue

        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            errors.append(f"{models_url} 返回内容不是 JSON")
            continue

        models = extract_model_ids(data)
        if not models:
            errors.append(f"{models_url} 未获取到模型列表")
            continue
        return candidate.rstrip("/"), models

    raise RuntimeError("\n".join(errors) if errors else "无法获取模型列表")


def request_models_payload(models_url, api_key):
    urllib_error = None
    try:
        return request_models_with_urllib(models_url, api_key)
    except RuntimeError as exc:
        urllib_error = str(exc)

    try:
        return request_models_with_curl(models_url, api_key)
    except RuntimeError as exc:
        curl_error = str(exc)

    if curl_error.startswith("未找到 curl"):
        raise RuntimeError(urllib_error)
    raise RuntimeError(f"{urllib_error}\n已尝试 curl 兜底：{curl_error}")


def request_models_with_urllib(models_url, api_key):
    request = urllib.request.Request(
        models_url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "curl/8.5.0",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{models_url} 返回 {exc.code}: {detail[:320]}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{models_url} 请求失败: {exc.reason}")


def request_models_with_curl(models_url, api_key):
    curl = shutil.which("curl.exe") or shutil.which("curl")
    if not curl:
        raise RuntimeError("未找到 curl")

    command = [
        curl,
        "-sS",
        "-L",
        "--max-time",
        "25",
        "-H",
        f"Authorization: Bearer {api_key}",
        "-H",
        "Accept: application/json",
        "-w",
        "\n__HTTP_STATUS__:%{http_code}",
        models_url,
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=creationflags,
        )
    except subprocess.SubprocessError as exc:
        raise RuntimeError(f"curl 请求失败: {exc}")

    output = result.stdout or ""
    marker = "\n__HTTP_STATUS__:"
    if marker in output:
        payload, status = output.rsplit(marker, 1)
        status = status.strip()
    else:
        payload, status = output, ""

    if result.returncode != 0:
        raise RuntimeError((result.stderr or "curl 请求失败").strip())
    if status and not status.startswith("2"):
        detail = payload.strip() or result.stderr.strip()
        raise RuntimeError(f"{models_url} 返回 {status}: {detail[:320]}")
    return payload.strip()


def test_model_chat(base_url, api_key, model):
    base_url = normalize_url(base_url)
    api_key = str(api_key).strip()
    model = str(model).strip()
    if not base_url or not api_key or not model:
        raise RuntimeError("请先填写 URL、Key，并选择模型。")

    errors = []
    chat_url = base_url.rstrip("/") + "/chat/completions"
    chat_body = {
        "model": model,
        "messages": [
            {"role": "user", "content": "请只回复 OK，用于接口连通性测试。"}
        ],
        "stream": False,
        "max_tokens": 32,
    }
    try:
        payload = request_json_payload(chat_url, api_key, chat_body)
        reply = extract_chat_reply(json.loads(payload))
        if reply:
            return reply
        errors.append(f"{chat_url} 未解析到回复内容")
    except Exception as exc:
        errors.append(str(exc))

    responses_url = base_url.rstrip("/") + "/responses"
    responses_body = {
        "model": model,
        "input": "请只回复 OK，用于接口连通性测试。",
        "max_output_tokens": 32,
    }
    try:
        payload = request_json_payload(responses_url, api_key, responses_body)
        reply = extract_responses_reply(json.loads(payload))
        if reply:
            return reply
        errors.append(f"{responses_url} 未解析到回复内容")
    except Exception as exc:
        errors.append(str(exc))

    raise RuntimeError("\n".join(errors))


def request_json_payload(url, api_key, body):
    urllib_error = None
    try:
        return request_json_with_urllib(url, api_key, body)
    except RuntimeError as exc:
        urllib_error = str(exc)

    try:
        return request_json_with_curl(url, api_key, body)
    except RuntimeError as exc:
        curl_error = str(exc)

    if curl_error.startswith("未找到 curl"):
        raise RuntimeError(urllib_error)
    raise RuntimeError(f"{urllib_error}\n已尝试 curl 兜底：{curl_error}")


def request_json_with_urllib(url, api_key, body):
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "curl/8.5.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{url} 返回 {exc.code}: {detail[:360]}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{url} 请求失败: {exc.reason}")


def request_json_with_curl(url, api_key, body):
    curl = shutil.which("curl.exe") or shutil.which("curl")
    if not curl:
        raise RuntimeError("未找到 curl")

    command = [
        curl,
        "-sS",
        "-L",
        "--max-time",
        "35",
        "-H",
        f"Authorization: Bearer {api_key}",
        "-H",
        "Accept: application/json",
        "-H",
        "Content-Type: application/json",
        "-d",
        json.dumps(body, ensure_ascii=False),
        "-w",
        "\n__HTTP_STATUS__:%{http_code}",
        url,
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=40,
            creationflags=creationflags,
        )
    except subprocess.SubprocessError as exc:
        raise RuntimeError(f"curl 请求失败: {exc}")

    output = result.stdout or ""
    marker = "\n__HTTP_STATUS__:"
    if marker in output:
        payload, status = output.rsplit(marker, 1)
        status = status.strip()
    else:
        payload, status = output, ""

    if result.returncode != 0:
        raise RuntimeError((result.stderr or "curl 请求失败").strip())
    if status and not status.startswith("2"):
        detail = payload.strip() or result.stderr.strip()
        raise RuntimeError(f"{url} 返回 {status}: {detail[:360]}")
    return payload.strip()


def extract_chat_reply(payload):
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not choices:
        return ""
    first = choices[0] if isinstance(choices, list) else None
    if not isinstance(first, dict):
        return ""
    message = first.get("message")
    if isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict):
                    text = item.get("text") or item.get("content")
                    if text:
                        parts.append(str(text))
                elif isinstance(item, str):
                    parts.append(item)
            return "".join(parts).strip()
    text = first.get("text")
    return str(text).strip() if text else ""


def extract_responses_reply(payload):
    if not isinstance(payload, dict):
        return ""
    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()

    output = payload.get("output")
    if not isinstance(output, list):
        return ""
    parts = []
    for item in output:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for content_item in content:
            if not isinstance(content_item, dict):
                continue
            text = content_item.get("text")
            if text:
                parts.append(str(text))
    return "".join(parts).strip()


def extract_model_ids(payload):
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return []

    models = []
    for item in data:
        if isinstance(item, dict) and item.get("id"):
            models.append(str(item["id"]))
        elif isinstance(item, str):
            models.append(item)
    return models


def write_auth_json(auth_path, api_key):
    try:
        data = json.loads(auth_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except json.JSONDecodeError:
        data = {}

    data["OPENAI_API_KEY"] = api_key
    auth_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_config_toml(config_path, base_url):
    text = config_path.read_text(encoding="utf-8")
    pattern = re.compile(r'(?m)^(\s*base_url\s*=\s*)(["\'])(.*?)(\2)')
    replacement = lambda match: f'{match.group(1)}"{escape_toml_string(base_url)}"'
    new_text, count = pattern.subn(replacement, text, count=1)

    if count == 0:
        if not text.endswith("\n"):
            text += "\n"
        new_text = text + f'base_url = "{escape_toml_string(base_url)}"\n'

    config_path.write_text(new_text, encoding="utf-8")


def escape_toml_string(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def draw_rounded_rect(canvas, x1, y1, x2, y2, radius, **kwargs):
    radius = min(radius, int((x2 - x1) / 2), int((y2 - y1) / 2))
    points = [
        x1 + radius, y1,
        x2 - radius, y1,
        x2, y1,
        x2, y1 + radius,
        x2, y2 - radius,
        x2, y2,
        x2 - radius, y2,
        x1 + radius, y2,
        x1, y2,
        x1, y2 - radius,
        x1, y1 + radius,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=16, **kwargs)


class RoundedFrame:
    def __init__(self, master, tk, outer_bg, fill, radius=18, shadow=True):
        self.frame = tk.Frame(master, bg=outer_bg, bd=0, highlightthickness=0)
        self.canvas = tk.Canvas(self.frame, bg=outer_bg, bd=0, highlightthickness=0)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.canvas.tk.call("lower", self.canvas._w)
        self.fill = fill
        self.radius = radius
        self.shadow = shadow
        self.frame.bind("<Configure>", self._draw)

    def _draw(self, event):
        width = max(event.width, 2)
        height = max(event.height, 2)
        self.canvas.delete("round")
        if self.shadow and width > 12 and height > 12:
            draw_rounded_rect(
                self.canvas,
                5,
                7,
                width - 3,
                height - 2,
                self.radius,
                fill=CARD_SHADOW,
                outline="",
                tags="round",
            )
        draw_rounded_rect(
            self.canvas,
            1,
            1,
            width - 7,
            height - 8,
            self.radius,
            fill=self.fill,
            outline="",
            tags="round",
        )
        self.canvas.tag_lower("round")

    def widget(self):
        return self.frame


class DesktopApp:
    def __init__(self, root, tk, ttk, messagebox, filedialog):
        self.root = root
        self.tk = tk
        self.ttk = ttk
        self.messagebox = messagebox
        self.filedialog = filedialog
        self.store = load_store()

        self.folder_var = tk.StringVar(value=self.store["folder"])
        self.url_var = tk.StringVar()
        self.key_var = tk.StringVar()
        self.name_var = tk.StringVar()
        self.model_var = tk.StringVar()
        self.status_var = tk.StringVar()
        self.test_status_var = tk.StringVar(value="填写 URL 和 Key 后点击测试。")
        self.tested_url = ""
        self.tested_key = ""
        self.tested_models = []
        self.chat_tested_model = ""
        self.chat_reply = ""
        self.edit_index = None

        self.root.title("CodexSwitch")
        self.set_window_icon()
        self.root.geometry("980x660")
        self.root.minsize(880, 580)
        self.root.configure(bg=BG)
        self.enable_dark_titlebar()
        self.configure_style()
        self.build_ui()
        self.refresh_location_status()
        self.show_list_page()
        self.root.after(80, self.present_startup_window)

    def set_window_icon(self):
        icon_path = app_icon_path()
        if not icon_path.exists():
            return
        try:
            self.root.iconbitmap(default=str(icon_path))
        except self.tk.TclError:
            pass

    def enable_dark_titlebar(self):
        if not sys.platform.startswith("win"):
            return
        try:
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            if not hwnd:
                hwnd = self.root.winfo_id()
            value = ctypes.c_int(1)
            for attribute in (20, 19):
                result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(hwnd),
                    ctypes.c_int(attribute),
                    ctypes.byref(value),
                    ctypes.sizeof(value),
                )
                if result == 0:
                    break
        except Exception:
            pass

    def present_startup_window(self):
        try:
            self.center_window()
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(250, lambda: self.root.attributes("-topmost", False))
            self.root.focus_force()
        except self.tk.TclError:
            pass

    def center_window(self):
        self.root.update_idletasks()
        width = self.root.winfo_width() or 980
        height = self.root.winfo_height() or 660
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        x = max(0, int((screen_width - width) / 2))
        y = max(0, int((screen_height - height) / 2))
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def configure_style(self):
        style = self.ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Cyber.TCombobox",
            fieldbackground=FIELD_BG,
            background=SURFACE_ALT_BG,
            foreground="#e9f2ff",
            arrowcolor=ACCENT,
            bordercolor=SOFT_LINE,
            lightcolor=SOFT_LINE,
            darkcolor=SOFT_LINE,
            padding=6,
        )

    def build_ui(self):
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        hero = self.tk.Canvas(self.root, height=106, highlightthickness=0, bg=BG)
        hero.grid(row=0, column=0, sticky="ew")
        hero.bind("<Configure>", self.draw_hero)

        hero_text = self.tk.Frame(hero, bg=BG)
        hero.create_window(28, 18, window=hero_text, anchor="nw")
        self.tk.Label(
            hero_text,
            text="CodexSwitch",
            bg=BG,
            fg=TEXT_MAIN,
            font=("Microsoft YaHei UI", 22, "bold"),
        ).grid(row=0, column=0, sticky="w")
        self.tk.Label(
            hero_text,
            text="URL / Key 管理器",
            bg=BG,
            fg=ACCENT,
            font=("Microsoft YaHei UI", 11, "bold"),
        ).grid(row=0, column=1, sticky="sw", padx=(12, 0), pady=(0, 5))
        self.tk.Label(
            hero_text,
            text="检测 .codex 位置，验证模型列表，一键切换 Codex 运行配置",
            bg=BG,
            fg="#a8bdd6",
            font=("Microsoft YaHei UI", 10),
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))

        shell = self.tk.Frame(self.root, bg=SHELL_BG, bd=0, highlightthickness=0)
        shell.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 14))
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(2, weight=1)

        path_card = self.make_surface(shell, fill=SURFACE_BG, outer_bg=SHELL_BG)
        path_card.grid(row=0, column=0, sticky="ew", padx=14, pady=10)
        path_card.columnconfigure(1, weight=1)

        self.tk.Label(
            path_card,
            text="配置文件夹",
            bg=SURFACE_BG,
            fg=TEXT_LABEL,
            font=("Microsoft YaHei UI", 10, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=(14, 10), pady=10)
        entry = self.make_entry(path_card, self.folder_var)
        entry.grid(row=0, column=1, sticky="ew", pady=10)
        entry.bind("<Return>", lambda _event: self.save_folder_from_entry())
        entry.bind("<FocusOut>", lambda _event: self.save_folder_from_entry())

        self.make_button(path_card, "检测位置", self.detect_location, "ghost").grid(row=0, column=2, padx=(10, 8), pady=10)
        self.make_button(path_card, "浏览", self.browse_folder, "ghost").grid(row=0, column=3, padx=(0, 14), pady=10)

        self.status_label = self.tk.Label(
            path_card,
            textvariable=self.status_var,
            bg="#0d241b",
            fg="#8ef0bb",
            anchor="w",
            padx=12,
            pady=8,
            font=("Microsoft YaHei UI", 9),
        )
        self.status_label.grid(row=1, column=0, columnspan=4, sticky="ew", padx=14, pady=(0, 10))

        nav = self.tk.Frame(shell, bg=SHELL_BG)
        nav.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 10))
        nav.columnconfigure(0, weight=1)
        self.page_title = self.tk.Label(
            nav,
            text="已添加配置",
            bg=SHELL_BG,
            fg="#eaf4ff",
            font=("Microsoft YaHei UI", 16, "bold"),
        )
        self.page_title.grid(row=0, column=0, sticky="w")
        self.nav_button = self.make_button(nav, "+ 添加配置", self.show_add_page, "primary")
        self.nav_button.grid(row=0, column=1, sticky="e")

        scroll_host = self.tk.Frame(shell, bg=SHELL_BG, bd=0, highlightthickness=0)
        scroll_host.grid(row=2, column=0, sticky="nsew", padx=14, pady=(0, 14))
        scroll_host.columnconfigure(0, weight=1)
        scroll_host.rowconfigure(0, weight=1)

        self.content_canvas = self.tk.Canvas(
            scroll_host,
            bg=SHELL_BG,
            bd=0,
            highlightthickness=0,
            yscrollincrement=24,
        )
        self.content_canvas.grid(row=0, column=0, sticky="nsew")

        self.scrollbar = self.tk.Scrollbar(
            scroll_host,
            orient="vertical",
            command=self.content_canvas.yview,
            bg="#132238",
            troughcolor="#07111f",
            activebackground="#256fe6",
            relief="flat",
            bd=0,
            width=12,
        )
        self.scrollbar.grid(row=0, column=1, sticky="ns", padx=(8, 0))
        self.content_canvas.configure(yscrollcommand=self.scrollbar.set)

        self.content = self.tk.Frame(self.content_canvas, bg=SHELL_BG, bd=0, highlightthickness=0)
        self.content.columnconfigure(0, weight=1)
        self.content.rowconfigure(0, weight=1)
        self.content_window = self.content_canvas.create_window(
            (0, 0),
            window=self.content,
            anchor="nw",
        )
        self.content.bind("<Configure>", self.update_scroll_region)
        self.content_canvas.bind("<Configure>", self.resize_content_window)
        self.content_canvas.bind("<Enter>", self.bind_mousewheel)
        self.content_canvas.bind("<Leave>", self.unbind_mousewheel)

    def draw_hero(self, event):
        canvas = event.widget
        canvas.delete("bg")
        width = max(event.width, 1)
        height = max(event.height, 1)
        for index in range(height):
            ratio = index / height
            r = int(7 + 14 * ratio)
            g = int(17 + 24 * ratio)
            b = int(31 + 54 * ratio)
            canvas.create_line(0, index, width, index, fill=f"#{r:02x}{g:02x}{b:02x}", tags="bg")
        canvas.create_oval(width - 245, -95, width + 75, 215, fill="#133f6a", outline="", tags="bg")
        canvas.create_oval(width - 155, 12, width + 36, 205, fill="#155166", outline="", tags="bg")
        canvas.create_line(0, height - 1, width, height - 1, fill="#182c45", tags="bg")
        canvas.tag_lower("bg")

    def make_surface(self, parent, fill=SURFACE_BG, outer_bg=SHELL_BG, radius=18, shadow=True, bg=None):
        if bg is not None:
            fill = bg
        return RoundedFrame(parent, self.tk, outer_bg, fill, radius=radius, shadow=shadow).widget()

    def make_entry(self, parent, variable, show=None):
        return self.tk.Entry(
            parent,
            textvariable=variable,
            show=show,
            bg=FIELD_BG,
            fg="#ecf6ff",
            insertbackground=ACCENT,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=SOFT_LINE,
            highlightcolor="#45d7ee",
            font=("Microsoft YaHei UI", 10),
        )

    def make_button(self, parent, text, command, kind):
        palette = {
            "primary": ("#256fe6", "#1f5fc5", "#ffffff"),
            "danger": ("#3a1720", "#5b2430", "#ffb3bd"),
            "ghost": ("#15243a", "#1e334e", "#d9eaff"),
        }
        bg, active, fg = palette[kind]
        return self.tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            activebackground=active,
            fg=fg,
            activeforeground=fg,
            relief="flat",
            bd=0,
            padx=16,
            pady=9,
            cursor="hand2",
            font=("Microsoft YaHei UI", 10, "bold"),
        )

    def update_scroll_region(self, _event=None):
        self.content_canvas.configure(scrollregion=self.content_canvas.bbox("all"))
        self.update_scrollbar_visibility()

    def resize_content_window(self, event):
        self.content_canvas.itemconfigure(self.content_window, width=event.width)
        self.update_scroll_region()

    def update_scrollbar_visibility(self):
        bbox = self.content_canvas.bbox("all")
        if not bbox:
            return
        content_height = bbox[3] - bbox[1]
        canvas_height = self.content_canvas.winfo_height()
        if content_height <= canvas_height + 2:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()

    def bind_mousewheel(self, _event=None):
        self.content_canvas.bind_all("<MouseWheel>", self.on_mousewheel)
        self.content_canvas.bind_all("<Button-4>", self.on_mousewheel)
        self.content_canvas.bind_all("<Button-5>", self.on_mousewheel)

    def unbind_mousewheel(self, _event=None):
        self.content_canvas.unbind_all("<MouseWheel>")
        self.content_canvas.unbind_all("<Button-4>")
        self.content_canvas.unbind_all("<Button-5>")

    def on_mousewheel(self, event):
        bbox = self.content_canvas.bbox("all")
        if not bbox:
            return
        content_height = bbox[3] - bbox[1]
        if content_height <= self.content_canvas.winfo_height():
            return
        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        else:
            delta = -1 * int(event.delta / 120)
        self.content_canvas.yview_scroll(delta, "units")

    def clear_content(self):
        for child in self.content.winfo_children():
            child.destroy()
        self.content_canvas.yview_moveto(0)
        self.root.after_idle(self.update_scroll_region)

    def save_folder_from_entry(self):
        self.store["folder"] = self.folder_var.get().strip()
        save_store(self.store)
        self.refresh_location_status()

    def detect_location(self):
        folder = str(default_codex_folder())
        self.folder_var.set(folder)
        self.store["folder"] = folder
        save_store(self.store)
        self.refresh_location_status()

    def browse_folder(self):
        folder = self.filedialog.askdirectory(
            title="选择包含 config.toml 和 auth.json 的文件夹",
            initialdir=self.folder_var.get() or str(user_home()),
        )
        if folder:
            self.folder_var.set(folder)
            self.save_folder_from_entry()

    def refresh_location_status(self):
        ok, message = location_message(self.folder_var.get())
        self.status_var.set(message)
        self.status_label.configure(
            bg="#0d241b" if ok else "#2a1620",
            fg="#8ef0bb" if ok else "#ffb3bd",
        )

    def active_profile_index(self):
        if not folder_has_config(self.folder_var.get()):
            return None
        current_url, current_key = read_current_config(self.folder_var.get())
        if not current_url or not current_key:
            return None
        for index, profile in enumerate(self.store["profiles"]):
            if normalize_url(profile.get("url", "")) == current_url and profile.get("key", "") == current_key:
                return index
        return None

    def show_list_page(self):
        self.clear_content()
        self.page_title.configure(text="已添加配置")
        self.nav_button.configure(text="+ 添加配置", command=self.show_add_page)
        profiles = self.store["profiles"]
        active_index = self.active_profile_index()

        if not profiles:
            empty = self.make_surface(self.content)
            empty.grid(row=0, column=0, sticky="nsew")
            empty.columnconfigure(0, weight=1)
            self.tk.Label(empty, text="还没有配置", bg=SURFACE_BG, fg="#f4f9ff", font=("Microsoft YaHei UI", 18, "bold")).grid(row=0, column=0, pady=(70, 8))
            self.tk.Label(empty, text="点击添加配置，测试通过后就能一键切换。", bg=SURFACE_BG, fg=TEXT_MUTED, font=("Microsoft YaHei UI", 10)).grid(row=1, column=0)
            self.make_button(empty, "立即添加", self.show_add_page, "primary").grid(row=2, column=0, pady=24)
            return

        panel = self.tk.Frame(self.content, bg=SHELL_BG)
        panel.grid(row=0, column=0, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        for index, profile in enumerate(profiles):
            is_active = index == active_index
            card_bg = "#12313a" if is_active else SURFACE_ALT_BG
            badge_bg = "#0f6b5f" if is_active else "#123f5c"
            badge_text = "ON" if is_active else str(index + 1).zfill(2)
            card = self.make_surface(panel, bg=card_bg)
            card.grid(row=index, column=0, sticky="ew", pady=(0, 12))
            card.columnconfigure(1, weight=1)
            self.tk.Label(card, text=badge_text, bg=badge_bg, fg=ACCENT, width=4, font=("Consolas", 12, "bold")).grid(row=0, column=0, rowspan=3, sticky="ns", padx=(14, 12), pady=14)

            title_row = self.tk.Frame(card, bg=card_bg)
            title_row.grid(row=0, column=1, sticky="w", pady=(14, 3))
            self.tk.Label(title_row, text=profile["name"], bg=card_bg, fg="#f5fbff", font=("Microsoft YaHei UI", 14, "bold")).grid(row=0, column=0, sticky="w")
            if is_active:
                self.tk.Label(
                    title_row,
                    text="使用中",
                    bg="#0f6b5f",
                    fg="#d9fff6",
                    padx=10,
                    pady=3,
                    font=("Microsoft YaHei UI", 9, "bold"),
                ).grid(row=0, column=1, sticky="w", padx=(12, 0))

            self.tk.Label(card, text=profile["url"], bg=card_bg, fg=TEXT_MUTED, font=("Microsoft YaHei UI", 9)).grid(row=1, column=1, sticky="w")
            self.tk.Label(card, text=f"{len(profile.get('models', []))} 个模型已验证", bg=card_bg, fg=ACCENT, font=("Microsoft YaHei UI", 9, "bold")).grid(row=2, column=1, sticky="w", pady=(4, 14))
            actions = self.tk.Frame(card, bg=card_bg)
            actions.grid(row=0, column=2, rowspan=3, padx=14, pady=14)
            use_button = self.make_button(actions, "使用中" if is_active else "使用", lambda selected=index: self.use_profile(selected), "primary")
            use_button.grid(row=0, column=0, padx=(0, 8))
            if is_active:
                use_button.configure(state="disabled", bg="#0f6b5f", disabledforeground="#d9fff6")
            self.make_button(actions, "编辑", lambda selected=index: self.show_edit_page(selected), "ghost").grid(row=0, column=1, padx=(0, 8))
            self.make_button(actions, "删除", lambda selected=index: self.delete_profile(selected), "danger").grid(row=0, column=2)

    def show_add_page(self):
        self.clear_content()
        self.edit_index = None
        self.page_title.configure(text="添加配置")
        self.nav_button.configure(text="返回列表", command=self.show_list_page)
        self.tested_url = ""
        self.tested_key = ""
        self.tested_models = []
        self.chat_tested_model = ""
        self.chat_reply = ""
        self.url_var.set("")
        self.key_var.set("")
        self.name_var.set("")
        self.model_var.set("")
        self.test_status_var.set("填写 URL 和 Key 后点击测试获取模型列表。")

        self.build_form("添加")
        self.disable_save_button()

    def show_edit_page(self, index):
        try:
            profile = self.store["profiles"][index]
        except IndexError:
            self.flash_status("编辑失败：选择的配置不存在。", "bad")
            return

        self.clear_content()
        self.edit_index = index
        self.page_title.configure(text="编辑配置")
        self.nav_button.configure(text="返回列表", command=self.show_list_page)
        self.url_var.set(profile["url"])
        self.key_var.set(profile["key"])
        self.name_var.set(profile["name"])
        self.tested_url = profile["url"]
        self.tested_key = profile["key"]
        self.tested_models = profile.get("models", [])
        self.chat_tested_model = self.tested_models[0] if self.tested_models else ""
        self.chat_reply = ""
        self.model_var.set(self.tested_models[0] if self.tested_models else "")
        self.test_status_var.set("已载入当前配置；如需更新模型列表请点击测试，之后再进行模型测试。")

        self.build_form("保存")
        if self.tested_models:
            self.model_combo.configure(values=self.tested_models, state="readonly")
        self.enable_save_button()

    def build_form(self, save_text):
        panel = self.make_surface(self.content)
        panel.grid(row=0, column=0, sticky="nsew")
        panel.columnconfigure(1, weight=1)

        self.tk.Label(panel, text="接口信息", bg=SURFACE_BG, fg="#f5fbff", font=("Microsoft YaHei UI", 16, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", padx=20, pady=(20, 4))
        self.tk.Label(panel, text="点击“测试”获取模型列表；点击“模型测试”发送一条短消息确认能回复。", bg=SURFACE_BG, fg=TEXT_MUTED, font=("Microsoft YaHei UI", 9)).grid(row=1, column=0, columnspan=2, sticky="w", padx=20, pady=(0, 18))

        self.add_field(panel, "URL", self.url_var, 2)
        self.add_field(panel, "Key", self.key_var, 3, show="*")
        self.add_field(panel, "名称", self.name_var, 4)

        self.tk.Label(panel, text="模型列表", bg=SURFACE_BG, fg=TEXT_LABEL, font=("Microsoft YaHei UI", 10, "bold")).grid(row=5, column=0, sticky="w", padx=(20, 12), pady=10)
        self.model_combo = self.ttk.Combobox(panel, textvariable=self.model_var, values=[], state="disabled", style="Cyber.TCombobox")
        self.model_combo.grid(row=5, column=1, sticky="ew", padx=(0, 20), pady=10, ipady=4)
        self.model_combo.bind("<<ComboboxSelected>>", lambda _event: self.on_model_selected())

        self.test_status = self.tk.Label(panel, textvariable=self.test_status_var, bg=FIELD_BG, fg="#9fb4cc", anchor="w", padx=12, pady=10, font=("Microsoft YaHei UI", 9), wraplength=720, justify="left")
        self.test_status.grid(row=6, column=1, sticky="ew", padx=(0, 20), pady=(4, 14))

        actions = self.tk.Frame(panel, bg=SURFACE_BG)
        actions.grid(row=7, column=1, sticky="e", padx=(0, 20), pady=(0, 20))
        self.test_button = self.make_button(actions, "测试", self.test_profile, "ghost")
        self.test_button.grid(row=0, column=0, padx=(0, 10))
        self.chat_test_button = self.make_button(actions, "模型测试", self.test_selected_model, "ghost")
        self.chat_test_button.grid(row=0, column=1, padx=(0, 10))
        self.save_button = self.make_button(actions, save_text, self.save_profile_from_form, "primary")
        self.save_button.grid(row=0, column=2)
        self.disable_chat_test_button()

    def add_field(self, parent, label, variable, row, show=None):
        self.tk.Label(parent, text=label, bg=SURFACE_BG, fg=TEXT_LABEL, font=("Microsoft YaHei UI", 10, "bold")).grid(row=row, column=0, sticky="w", padx=(20, 12), pady=10)
        entry = self.make_entry(parent, variable, show=show)
        entry.grid(row=row, column=1, sticky="ew", padx=(0, 20), pady=10, ipady=6)
        return entry

    def set_test_status(self, text, kind="normal"):
        colors = {
            "normal": (FIELD_BG, "#9fb4cc"),
            "ok": ("#0d241b", "#8ef0bb"),
            "bad": ("#2a1620", "#ffb3bd"),
        }
        bg, fg = colors[kind]
        self.test_status_var.set(text)
        if hasattr(self, "test_status"):
            self.test_status.configure(bg=bg, fg=fg)

    def disable_save_button(self):
        if hasattr(self, "save_button"):
            self.save_button.configure(state="disabled", bg="#1e334e", fg="#6d839c")

    def enable_save_button(self):
        self.save_button.configure(state="normal", bg="#256fe6", fg="#ffffff")

    def disable_chat_test_button(self):
        if hasattr(self, "chat_test_button"):
            self.chat_test_button.configure(state="disabled", bg="#1e334e", fg="#6d839c")

    def enable_chat_test_button(self):
        if hasattr(self, "chat_test_button"):
            self.chat_test_button.configure(state="normal", bg="#15243a", fg="#d9eaff")

    def on_model_selected(self):
        selected = self.model_var.get().strip()
        if selected and selected != self.chat_tested_model:
            self.chat_reply = ""
            self.disable_save_button()
            self.set_test_status("已切换模型，请点击“模型测试”确认该模型能回复。", "normal")

    def test_profile(self):
        url = normalize_url(self.url_var.get())
        key = self.key_var.get().strip()
        if not url or not key:
            self.set_test_status("请填写 URL 和 Key。", "bad")
            return
        self.test_button.configure(state="disabled")
        self.disable_save_button()
        self.disable_chat_test_button()
        self.set_test_status("正在获取模型列表 ...", "normal")
        threading.Thread(target=self.run_test, args=(url, key), daemon=True).start()

    def run_test(self, url, key):
        try:
            tested_url, models = fetch_models(url, key)
        except Exception as exc:
            error_message = str(exc)
            self.root.after(0, lambda msg=error_message: self.test_failed(msg))
            return
        self.root.after(0, lambda tested_url=tested_url, key=key, models=models: self.test_passed(tested_url, key, models))

    def test_passed(self, tested_url, key, models):
        self.tested_url = tested_url
        self.tested_key = key
        self.tested_models = models
        self.chat_tested_model = ""
        self.chat_reply = ""
        self.url_var.set(tested_url)
        self.model_combo.configure(values=models, state="readonly")
        if models:
            self.model_var.set(models[0])
        else:
            self.model_var.set("")
        self.set_test_status(f"模型列表已获取：共 {len(models)} 个模型；请选择模型并点击“模型测试”。", "ok")
        self.test_button.configure(state="normal")
        self.enable_chat_test_button()
        self.disable_save_button()

    def test_failed(self, error):
        self.tested_url = ""
        self.tested_key = ""
        self.tested_models = []
        self.chat_tested_model = ""
        self.chat_reply = ""
        self.model_var.set("")
        if hasattr(self, "model_combo"):
            self.model_combo.configure(values=[], state="disabled")
        self.set_test_status(error, "bad")
        self.test_button.configure(state="normal")
        self.disable_chat_test_button()
        self.disable_save_button()

    def test_selected_model(self):
        url = normalize_url(self.url_var.get())
        key = self.key_var.get().strip()
        model = self.model_var.get().strip()
        if not url or not key or not model:
            self.set_test_status("请先填写 URL、Key，并选择模型。", "bad")
            return
        self.test_button.configure(state="disabled")
        self.chat_test_button.configure(state="disabled")
        self.disable_save_button()
        self.set_test_status(f"正在用 {model} 发送测试消息 ...", "normal")
        threading.Thread(target=self.run_selected_model_test, args=(url, key, model), daemon=True).start()

    def run_selected_model_test(self, url, key, model):
        try:
            reply = test_model_chat(url, key, model)
        except Exception as exc:
            error_message = str(exc)
            self.root.after(0, lambda msg=error_message: self.selected_model_test_failed(msg))
            return
        self.root.after(0, lambda model=model, reply=reply: self.selected_model_test_passed(model, reply))

    def selected_model_test_passed(self, model, reply):
        self.chat_tested_model = model
        self.chat_reply = reply
        self.set_test_status(f"模型测试通过：{model} 回复：{reply[:120]}", "ok")
        self.test_button.configure(state="normal")
        self.enable_chat_test_button()
        self.enable_save_button()

    def selected_model_test_failed(self, error):
        self.chat_tested_model = ""
        self.chat_reply = ""
        self.set_test_status(error, "bad")
        self.test_button.configure(state="normal")
        self.enable_chat_test_button()
        self.disable_save_button()

    def save_profile_from_form(self):
        name = self.name_var.get().strip()
        key = self.key_var.get().strip()
        url = normalize_url(self.url_var.get())
        if not name:
            self.set_test_status("请填写名称。", "bad")
            return
        if not self.tested_url or not key:
            self.set_test_status("请先测试，测试通过后才能保存。", "bad")
            return
        if url != self.tested_url or key != self.tested_key:
            self.set_test_status("URL 或 Key 已修改，请重新测试后再保存。", "bad")
            self.disable_save_button()
            return
        if not self.chat_reply:
            self.set_test_status("请先完成模型测试，确认模型能回复。", "bad")
            self.disable_save_button()
            return

        profile = {"name": name, "url": self.tested_url, "key": key, "models": self.tested_models}
        if self.edit_index is None:
            self.store["profiles"].append(profile)
            message = f"已添加配置：{name}"
        else:
            try:
                self.store["profiles"][self.edit_index] = profile
            except IndexError:
                self.set_test_status("保存失败：选择的配置不存在。", "bad")
                return
            message = f"已保存配置：{name}"

        save_store(self.store)
        self.url_var.set("")
        self.key_var.set("")
        self.name_var.set("")
        self.edit_index = None
        self.show_list_page()
        self.flash_status(message, "ok")

    def delete_profile(self, index):
        try:
            profile = self.store["profiles"][index]
        except IndexError:
            self.flash_status("删除失败：选择的配置不存在。", "bad")
            return

        if not self.messagebox.askyesno("删除配置", f"确定删除“{profile['name']}”吗？"):
            return

        del self.store["profiles"][index]
        save_store(self.store)
        self.show_list_page()
        self.flash_status(f"已删除配置：{profile['name']}", "ok")

    def flash_status(self, text, kind="ok"):
        self.status_var.set(text)
        self.status_label.configure(bg="#0d241b" if kind == "ok" else "#2a1620", fg="#8ef0bb" if kind == "ok" else "#ffb3bd")
        self.root.after(2200, self.refresh_location_status)

    def use_profile(self, index):
        try:
            profile = self.store["profiles"][index]
        except IndexError:
            self.flash_status("使用失败：选择的配置不存在。", "bad")
            return

        folder = Path(self.folder_var.get().strip()).expanduser()
        if not folder_has_config(folder):
            self.refresh_location_status()
            self.flash_status("当前位置未同时找到 config.toml 和 auth.json。", "bad")
            return

        try:
            write_auth_json(folder / AUTH_FILE_NAME, profile["key"])
            write_config_toml(folder / CONFIG_FILE_NAME, profile["url"])
        except Exception as exc:
            self.flash_status(f"使用失败：{exc}", "bad")
            return

        self.store["folder"] = str(folder)
        save_store(self.store)
        self.show_list_page()
        self.flash_status(f"使用成功：已切换到 {profile['name']}", "ok")


def run_desktop():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    print("CodexSwitch starting...", flush=True)
    root = tk.Tk()
    try:
        root.call("tk", "scaling", 1.25)
    except tk.TclError:
        pass
    DesktopApp(root, tk, ttk, messagebox, filedialog)
    print("CodexSwitch window ready.", flush=True)
    root.mainloop()


if __name__ == "__main__":
    run_desktop()
