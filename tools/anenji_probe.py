"""One-shot READ-ONLY probe of an EyBond/SmartESS Wi-Fi stick.

Listens on TCP, asks the stick (unicast UDP) to dial in, reads identity and
telemetry with Modbus FC03 only, prints them, then exits. Never writes.

Usage: python3 -I anenji_probe.py <stick_ip> <our_ip> [port]
"""
import socket
import sys
import time

STICK_IP, OUR_IP = sys.argv[1], sys.argv[2]
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 8899
SLAVE = 1
TIMEOUT = 15.0


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def build_read(addr: int, count: int) -> bytes:
    pdu = bytes([SLAVE, 3]) + addr.to_bytes(2, "big") + count.to_bytes(2, "big")
    return pdu + crc16(pdu).to_bytes(2, "little")


def mask(s: str) -> str:
    return ("*" * max(0, len(s) - 4)) + s[-4:] if s else "(blank)"


class Link:
    def __init__(self, conn: socket.socket):
        self.c = conn
        self.buf = b""

    def _recv_until(self, need) -> bytes:
        deadline = time.monotonic() + TIMEOUT
        while True:
            n = need(self.buf)
            if n is not None and len(self.buf) >= n:
                frame, self.buf = self.buf[:n], self.buf[n:]
                return frame
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"no complete answer, {len(self.buf)} bytes buffered")
            self.c.settimeout(left)
            chunk = self.c.recv(1024)
            if not chunk:
                raise ConnectionError("stick closed the connection")
            self.buf += chunk

    def at(self, cmd: str) -> str:
        self.c.sendall(f"AT+{cmd}?\r\n".encode())

        def need(b):
            i = b.find(b"\r\n")
            return None if i < 0 else i + 2

        line = self._recv_until(need)
        if not line.startswith(b"AT+"):
            raise ValueError(f"not an AT reply: {line[:40].hex()}")
        text = line[3:-2].decode("ascii", "replace")
        name, _, value = text.partition(":")
        if name != cmd:
            raise ValueError(f"reply for {name!r}, expected {cmd!r}")
        return value

    def read(self, addr: int, count: int) -> list[int]:
        self.c.sendall(build_read(addr, count))

        def need(b):
            if len(b) < 2:
                return None
            if b[1] & 0x80:
                return 5
            if b[1] in (3, 4):
                return None if len(b) < 3 else 3 + b[2] + 2
            raise ValueError(f"unexpected function 0x{b[1]:02x}: {b[:16].hex()}")

        frame = self._recv_until(need)
        if crc16(frame[:-2]) != int.from_bytes(frame[-2:], "little"):
            raise ValueError("CRC mismatch")
        if frame[1] & 0x80:
            raise ValueError(f"modbus exception 0x{frame[2]:02x} at {addr}")
        data = frame[3:-2]
        if len(data) != count * 2:
            raise ValueError(f"asked {count} regs, got {len(data) // 2}")
        time.sleep(0.15)
        return [int.from_bytes(data[i:i + 2], "big") for i in range(0, len(data), 2)]


def ascii_words(words) -> str:
    raw = b"".join(w.to_bytes(2, "big") for w in words)
    return raw.split(b"\x00", 1)[0].decode("ascii", "replace")


def s16(w: int) -> int:
    return w - 0x10000 if w & 0x8000 else w


def main() -> int:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", PORT))
    srv.listen(2)
    srv.settimeout(1.0)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    announce = f"set>server={OUR_IP}:{PORT};".encode()

    conn = None
    start = time.monotonic()
    next_announce = 0.0
    while time.monotonic() - start < 120:
        if time.monotonic() >= next_announce:
            udp.sendto(announce, (STICK_IP, 58899))
            print(f"[{time.monotonic() - start:5.1f}s] announce sent")
            next_announce = time.monotonic() + 10
        try:
            c, peer = srv.accept()
        except socket.timeout:
            continue
        if peer[0] != STICK_IP:
            print(f"refused connection from {peer[0]}")
            c.close()
            continue
        conn = c
        print(f"[{time.monotonic() - start:5.1f}s] stick connected from {peer[0]}:{peer[1]}")
        break
    if conn is None:
        print("stick never connected")
        return 1
    srv.close()

    link = Link(conn)
    try:
        dtupn = link.at("DTUPN")
        print("collector PN:", mask(dtupn))
        dev_type = link.read(171, 1)[0]
        proto = link.read(184, 1)[0]
        serial = ascii_words(link.read(186, 12))
        try:
            fw = ascii_words(link.read(626, 8))
        except Exception as e:  # noqa: BLE001
            fw = f"(unavailable: {e})"
        print(f"device type 0x{dev_type:04x}  protocol {proto}  serial {mask(serial)}  fw {fw}")

        t = link.read(201, 32)  # 201..232
        r = lambda a: t[a - 201]
        print("raw 201..232:", t)
        modes = {0: "Power on", 1: "Standby", 2: "Line", 3: "Off-grid (battery)", 4: "Bypass", 5: "Charging", 6: "Fault"}
        print(f"mode           {r(201)} {modes.get(r(201), '?')}")
        print(f"grid           {r(202) / 10:.1f} V  {r(203) / 100:.2f} Hz  {s16(r(204))} W")
        print(f"AC charging    {s16(r(209))} W")
        print(f"output         {r(210) / 10:.1f} V  {r(211) / 10:.1f} A  {r(212) / 100:.2f} Hz")
        print(f"load           {s16(r(213))} W  {r(214)} VA  {r(225)} %")
        print(f"battery        {r(215) / 10:.1f} V  {s16(r(216)) / 10:.1f} A(216)  {s16(r(217))} W(217)  {s16(r(232)) / 10:.1f} A(232)  SOC {r(229)} %")
        print(f"bus            {r(218) / 10:.1f} V")
        print(f"PV             {r(219) / 10:.1f} V  {r(220) / 10:.1f} A  {r(223)} W  charging {s16(r(224))} W")
        print(f"temps          DC-DC {s16(r(226))} C  inverter {s16(r(227))} C")

        f = link.read(100, 2)
        print("fault words 100..101:", f)
        s1 = link.read(300, 22)  # 300..321
        s2 = link.read(322, 22)  # 322..343
        print("settings 300..321:", s1)
        print("settings 322..343:", s2)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
