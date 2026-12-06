"""RAMEN's standard library, written in Python.

'import math' finds a file math.rmn first (in the program's folder or in a
lib/ folder). If there is none, it uses the modules in this file.
Each module is a dictionary: name -> function, or name -> value.
"""

import json as python_json
import math as python_math
import os as python_os
import random as python_random
import sys
import time as python_time
import urllib.error
import urllib.request

from values import INT_MAX, INT_MIN, NONE, Some, base_type, type_name


class StdlibError(Exception):
    """A library function was used wrongly. The message says how."""


class ExitProgram(Exception):
    """os.exit(code): stop the program."""

    def __init__(self, code=0):
        super().__init__(code)
        self.code = code


ARGS = []


def set_args(args):
    ARGS[:] = [str(a) for a in args]


def number(value, what="the argument"):
    if type(value) not in (int, float):
        raise StdlibError(f"{what} must be a number, not {type_name(value)}")
    return value


def text(value, what="the argument"):
    if type(value) is not str:
        raise StdlibError(f"{what} must be a str, not {type_name(value)}")
    return value


# ----- io -----

def read_file(path):
    with open(text(path, "the path"), encoding="utf-8") as file:
        return file.read()


def write_file(path, content):
    with open(text(path, "the path"), "w", encoding="utf-8", newline="") as file:
        file.write(text(content, "the text"))
    return NONE


def append_file(path, content):
    with open(text(path, "the path"), "a", encoding="utf-8", newline="") as file:
        file.write(text(content, "the text"))
    return NONE


def file_exists(path):
    return python_os.path.exists(text(path, "the path"))


def read_line(prompt=""):
    sys.stdout.write(text(prompt, "the prompt"))
    sys.stdout.flush()
    line = sys.stdin.readline()
    if line == "":
        raise StdlibError("input reached the end of the input")
    return line.rstrip("\r\n")


IO = {"read_file": read_file, "write_file": write_file, "append_file": append_file,
      "exists": file_exists, "input": read_line}


# ----- math -----

def math_function(function, name):
    def wrapper(*args):
        try:
            result = function(*[number(a) for a in args])
        except (ValueError, OverflowError):
            raise StdlibError(f"math domain error in {name}") from None
        if type(result) is int and not INT_MIN <= result <= INT_MAX:
            raise StdlibError(f"integer overflow in {name} (ints are 64-bit)")
        return result
    return wrapper


MATH = {
    "sqrt": math_function(python_math.sqrt, "sqrt"),
    "pow": math_function(lambda a, b: float(python_math.pow(a, b)), "pow"),
    "floor": math_function(python_math.floor, "floor"),
    "ceil": math_function(python_math.ceil, "ceil"),
    "abs": math_function(abs, "abs"),
    "sin": math_function(python_math.sin, "sin"),
    "cos": math_function(python_math.cos, "cos"),
    "tan": math_function(python_math.tan, "tan"),
    "log": math_function(python_math.log, "log"),
    "exp": math_function(python_math.exp, "exp"),
    "pi": python_math.pi,
    "e": python_math.e,
}


# ----- random -----

def random_choice(items):
    if base_type(items) is not list or not items:
        raise StdlibError("choice needs a list that is not empty")
    return python_random.choice(items)


def random_int(low, high):
    if type(low) is not int or type(high) is not int or low > high:
        raise StdlibError("randint needs two whole numbers, low first")
    return python_random.randint(low, high)


def random_seed(value):
    python_random.seed(value)
    return NONE


RANDOM = {"random": python_random.random, "randint": random_int,
          "choice": random_choice, "seed": random_seed}


# ----- time -----

def sleep(seconds):
    python_time.sleep(max(0, number(seconds, "the seconds")))
    return NONE


def format_time(seconds, pattern="%Y-%m-%d %H:%M:%S"):
    return python_time.strftime(text(pattern, "the pattern"),
                                python_time.localtime(number(seconds, "the time")))


TIME = {"now": python_time.time, "sleep": sleep, "format": format_time}


# ----- json -----

def to_json_value(value):
    if value is NONE:
        return None
    kind = base_type(value)
    if kind in (bool, int, float, str):
        return value
    if kind is list:
        return [to_json_value(item) for item in value]
    if kind is dict:
        return {key if type(key) is str else str(key): to_json_value(item)
                for key, item in value.items()}
    if kind is Some:
        return to_json_value(value.value)
    raise StdlibError(f"a {type_name(value)} cannot be turned into JSON")


def from_json_value(value):
    if value is None:
        return NONE
    if type(value) is list:
        return [from_json_value(item) for item in value]
    if type(value) is dict:
        return {key: from_json_value(item) for key, item in value.items()}
    if type(value) is int and not INT_MIN <= value <= INT_MAX:
        raise StdlibError("integer overflow: the JSON number does not fit in 64 bits")
    return value


def json_parse(source):
    try:
        return from_json_value(python_json.loads(text(source, "the text")))
    except python_json.JSONDecodeError as error:
        raise StdlibError(f"invalid JSON: {error}") from None


def json_stringify(value, indent=0):
    if type(indent) is not int:
        raise StdlibError("indent must be a whole number")
    return python_json.dumps(to_json_value(value), indent=indent or None,
                             ensure_ascii=False)


JSON = {"parse": json_parse, "stringify": json_stringify}


# ----- os and sys -----

def program_args():
    return list(ARGS)


def environment(name, default=NONE):
    return python_os.environ.get(text(name, "the name"), default)


def exit_program(code=0):
    if type(code) is not int:
        raise StdlibError("the exit code must be a whole number")
    raise ExitProgram(code)


def list_folder(path):
    return sorted(python_os.listdir(text(path, "the path")))


def remove_file(path):
    python_os.remove(text(path, "the path"))
    return NONE


OS = {"args": program_args, "env": environment, "exit": exit_program,
      "cwd": python_os.getcwd, "exists": file_exists, "listdir": list_folder,
      "remove": remove_file}

SYS = {"args": program_args, "env": environment, "exit": exit_program,
       "platform": sys.platform}


# ----- http -----

def reply_to_dict(response, body, status):
    return {"status": status, "ok": 200 <= status < 300,
            "text": body.decode("utf-8", errors="replace"),
            "headers": {k.lower(): v for k, v in response.headers.items()}}


def http_request(url, data=None, timeout=10):
    text(url, "the url")
    if not url.startswith(("http://", "https://")):
        raise StdlibError("the url must start with http:// or https://")
    request = urllib.request.Request(url, data=data,
                                     headers={"User-Agent": "RAMEN"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return reply_to_dict(response, response.read(), response.status)
    except urllib.error.HTTPError as error:  # 404 and friends are answers too
        return reply_to_dict(error, error.read(), error.code)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise StdlibError(f"could not reach {url}: "
                          f"{getattr(error, 'reason', error)}") from None


def http_get(url):
    return http_request(url)


def http_post(url, body=""):
    return http_request(url, text(body, "the body").encode("utf-8"))


def http_get_json(url):
    reply = http_request(url)
    if not reply["ok"]:
        raise StdlibError(f"{url} answered with status {reply['status']}")
    return json_parse(reply["text"])


def http_serve(port, routes, limit=0):
    """Answer GET requests. routes maps a path such as "/" to the text to
    send. After 'limit' requests it stops (0 means: never stop)."""
    import http.server

    if type(port) is not int or base_type(routes) is not dict or type(limit) is not int:
        raise StdlibError("serve needs a port (int), routes (dict) and a limit (int)")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = routes.get(self.path.split("?")[0])
            status = 200 if body is not None else 404
            data = (body if type(body) is str else "not found").encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", port), Handler)
    print(f"Serving on http://127.0.0.1:{server.server_address[1]}", flush=True)
    try:
        served = 0
        while limit == 0 or served < limit:
            server.handle_request()
            served += 1
    finally:
        server.server_close()
    return NONE


HTTP = {"get": http_get, "post": http_post, "get_json": http_get_json,
        "serve": http_serve}

MODULES = {"io": IO, "math": MATH, "random": RANDOM, "time": TIME, "json": JSON,
           "os": OS, "sys": SYS, "http": HTTP}


def get_module(name):
    """The members of a built-in module, or None."""
    return MODULES.get(name)
