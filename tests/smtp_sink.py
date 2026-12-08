import socket, threading
class Sink:
    def __init__(self, port=0):
        self.msgs = []; self.s = socket.socket(); self.s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.s.bind(("127.0.0.1", port)); self.s.listen(5); self.port = self.s.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()
    def _loop(self):
        while True:
            c, _ = self.s.accept(); threading.Thread(target=self._h, args=(c,), daemon=True).start()
    def _h(self, c):
        f = c.makefile("rwb"); w = lambda x: (f.write(x.encode() + b"\r\n"), f.flush())
        w("220 sink"); data = None
        while True:
            line = f.readline().decode(errors="replace")
            if not line: break
            if data is not None:
                if line.strip() == ".": self.msgs.append("".join(data)); data = None; w("250 ok")
                else: data.append(line)
                continue
            cmd = line[:4].upper()
            if cmd in ("EHLO", "HELO"): w("250 sink")
            elif cmd == "DATA": data = []; w("354 go")
            elif cmd == "QUIT": w("221 bye"); break
            else: w("250 ok")
        c.close()
