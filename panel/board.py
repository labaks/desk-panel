"""Доска проектов (Projboard) на домашнем сервере: доска открывается с телефона, даже когда компьютер выключен.

Файлы TASKS.md живут здесь. Как только какой-то из них изменился, на сервер уходит свежая копия всей доски (данные
страницы и сами TASKS.md). Правки, сделанные на телефоне, сервер отдаёт вместе с «входящими» (share.py): здесь они
вносятся в настоящие файлы теми же функциями, что и правки на доске компьютера, а их итог едет вместе со следующей
копией — поэтому ни одна правка не внесётся дважды и не потеряется.

config.json: "projboard" — путь к projboard.py. Нет его — доска никуда не отправляется.
Включить:  python -m panel.board --set-projboard ПУТЬ
"""
import hashlib
import importlib.util
import json
import os
import sys
import threading
import time
import zlib

from .common import CFG_DIR, load_json, log, save_json
from .server import load_cfg, save_cfg

STATE = os.path.join(CFG_DIR, "board.json")      # итоги правок: {номер: {ok, message, sent}}
CHECK_S, FULL_S, RETRY_S = 3, 600, 30
KEEP = 300                                       # столько последних правок помним
VOLATILE = ("generated_at", "lan_urls")          # меняются сами по себе, это не повод отправлять доску


class Board:
    def __init__(self, share):
        self.share = share
        self.hash = "-"                          # копия, которую сервер принял последней
        self.ops, self.force = [], False
        self.kick, self.idle = threading.Event(), threading.Event()
        self.pb, self.pb_mtime = None, None
        self.paths = set()                       # папки проектов, которые есть на доске
        self.watch, self.seen, self.full_at = set(), None, 0
        self.retry_at, self.err = 0, None

    @property
    def ready(self):
        return bool(self.share.ready and self.share.cfg.get("projboard"))

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()

    def take(self, r):
        """Ответ сервера на запрос входящих: правки с телефона, просьба прислать доску. Ждёт, пока всё сделано."""
        if not (r.get("ops") or r.get("need")):
            return
        self.idle.clear()
        self.ops, self.force = r.get("ops") or [], True
        self.kick.set()
        self.idle.wait(90)

    def run(self):
        while True:
            self.kick.wait(CHECK_S)
            self.kick.clear()
            try:
                if self.ready:
                    self.step()
                    self.err = None
            except Exception as e:
                self.retry_at = time.time() + RETRY_S
                if str(e) != self.err:           # в лог — один раз, пока причина не сменится
                    self.err = str(e)
                    log.warning("board: %s", e, exc_info=type(e).__name__ != "ShareError")
            finally:
                self.idle.set()

    # ----- доска
    def load(self):
        """projboard.py; после правок в нём берётся новый."""
        path = self.share.cfg["projboard"]
        mtime = os.stat(path).st_mtime_ns
        if mtime != self.pb_mtime:
            spec = importlib.util.spec_from_file_location("projboard", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.pb, self.pb_mtime = mod, mtime
        return self.pb

    def stamp(self):
        """Меняется вместе с досками, коммитами и списком проектов; считается за миллисекунды."""
        out = []
        for p in sorted(self.watch):
            try:
                st = os.stat(p)
                out.append((p, st.st_mtime_ns, st.st_size if os.path.isfile(p) else 0))
            except OSError:
                pass
        return out

    def collect(self):
        """(данные страницы, {папка: TASKS.md}, {папка: последний занятый номер задачи})."""
        pb = self.load()
        env = os.environ
        cfg = pb.Config.from_env(env, "127.0.0.1", 0)
        cfg.editable = True                      # с полными путями: по ним возвращаются правки
        data = pb.collect(cfg)
        self.paths = {p["abs_path"] for p in data["projects"]}
        self.watch = {pb.projects_file(env), self.share.cfg["projboard"], *(g["abs_path"] for g in data["groups"])}
        files, last = {}, {}
        for p in data["projects"]:
            path = p["abs_path"]
            self.watch.update(os.path.join(path, *n) for n in (("TASKS.md",), ("MAP.json",), (".git", "logs", "HEAD")))
            if p["has_tasks"]:
                with open(os.path.join(path, "TASKS.md"), encoding="utf-8", errors="replace", newline="") as f:
                    files[path] = f.read()
                num = pb.next_task_id(path, files[path], p["tasks"])
                if num:
                    prefix, n = num.rsplit("-", 1)
                    last[path] = f"{prefix}-{int(n) - 1:0{len(n)}d}"
        return data, files, last

    def step(self):
        results = load_json(STATE)
        ops, self.ops = self.ops, []
        new = [op for op in ops if op["id"] not in results]
        if new and not self.paths:
            self.collect()
        for op in new:
            results[op["id"]] = self.apply(op)
            save_json(STATE, results)
        for op in ops:
            results[op["id"]]["sent"] = False    # сервер спрашивает — значит, итога он ещё не видел
        now, stamp = time.time(), self.stamp()
        if not new:
            if now < self.retry_at or not (self.force or stamp != self.seen or now - self.full_at > FULL_S):
                return
        data, files, last = self.collect()
        # состояние файлов — до сбора: изменились во время него — соберём ещё раз
        self.seen, self.full_at = stamp if self.seen is not None else self.stamp(), now
        body = {"data": data, "files": files, "last": last}
        digest = hashlib.sha256(json.dumps(
            dict(body, data={k: v for k, v in data.items() if k not in VOLATILE}), sort_keys=True).encode()).hexdigest()
        if digest == self.hash and not self.force:
            return
        report = [{"id": k, "ok": v["ok"], "message": v["message"]} for k, v in results.items() if not v.get("sent")]
        raw = zlib.compress(json.dumps(dict(body, hash=digest, results=report), ensure_ascii=False).encode(), 6)
        r = self.share.call("/api/dev/board", data=raw, headers={"Content-Type": "application/zlib"}, timeout=60)
        if r.get("error"):
            raise RuntimeError(r["error"])
        self.hash, self.force = digest, False
        if results:
            for v in results.values():
                v["sent"] = True
            save_json(STATE, dict(list(results.items())[-KEEP:]))

    def apply(self, op):
        """Правка с телефона — в настоящий TASKS.md; только у проектов, которые есть на доске."""
        try:
            if op["path"] not in self.paths:
                ok, message = False, "проекта больше нет на доске"
            else:
                _, ok, message = self.load().apply_edit(op["path"], op["kind"], op["body"])
        except Exception as e:
            log.exception("board: edit")
            ok, message = False, f"на компьютере не получилось: {e}"
        log.info("board: %s from the site, %s: %s", op.get("kind"), "done" if ok else "refused", message)
        return {"ok": bool(ok), "message": str(message)}


def main(argv):
    if len(argv) == 2 and argv[0] == "--set-projboard" and os.path.isfile(argv[1]):
        cfg = load_cfg()
        cfg["projboard"] = os.path.abspath(argv[1])
        save_cfg(cfg)
        print("Готово. Доска появится на сервере, когда «Панель» перезапустится.")
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
