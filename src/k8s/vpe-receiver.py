# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Receive the Voice PEs' raw microphone streams (voice-rig firmware/rig_stream.h) and keep lossless audio around wakes.

Ported from voice-rig's vpe_receiver.py, which ran on Adam's laptop and kept whole streams. The protocol handling (NACK
re-send requests, reordering, gap filling, stream restarts) is the same. What's kept differs:

- Streams ("Stream audio to rig" on): only a window from 5 s before to 15 s after each wake word, as 2-channel 32-bit
  FLAC, exactly the I2S samples the device sent. A wake inside an open window extends it instead of starting another.
- Wake captures ("Capture wakes to rig" on, streaming off): the 16-bit mono clip as the device sent it, as FLAC.

Files go to <DATA_DIR>/<device>/<YYYY-MM-DD>/<HHMMSS>_<wake|capture>.flac (UTC), each with a .json beside it.
Standard library only; needs the `flac` CLI (>= 1.4 for 32-bit).
"""
import json, os, queue, shutil, signal, socket, struct, subprocess, threading, time
from datetime import datetime, timezone

PORT = int(os.environ.get('PORT', '5005'))
ROOT = os.environ.get('DATA_DIR', '/data')
FRAME = 8                      # bytes per frame: 2 channels x int32
SR = 16000
PKT_FRAMES = 1400 // FRAME     # frames per full VPR1 packet (the fallback fill for a lost packet)
# Each I2S read is 256 frames (2048 bytes), sent as a 175-frame packet then an 81-frame one (firmware/rig_stream.h splits
# at 1400 bytes). So a lost run's length follows from the packets either side of it, without assuming every lost
# packet was full.
HALVES = (175, 81)
WAIT = 2.0                     # seconds to wait for a missing packet (reordered or re-sent) before filling silence
NACK_EVERY = 0.3               # re-ask for still-missing packets this often
NAMES = {'20f83b09e89f': 'voicepe_09e89f', '20f83b09d5d2': 'voicepe_09d5d2'}
PRE, POST = 5 * SR, 15 * SR    # wake window, in frames
HIST = PRE + 10 * SR           # audio kept before the newest frame: the pre-roll, plus room for a late (re-sent) wake's pre-roll
MAX_WINDOW = 120 * SR          # stop extending a window past this (bounds memory if wakes keep coming)
CAPTURE_GAIN_LAPTOP = 4        # the laptop receiver saved captures as clip(x * 4); these are saved as sent (x1)
# local-path doesn't enforce the PVC's size, so stop saving past it ourselves, and before the node's disk gets nearly full
QUOTA = int(float(os.environ.get('QUOTA_GB', '20')) * 2**30)
MIN_FREE = int(float(os.environ.get('MIN_FREE_GB', '10')) * 2**30)


def log(msg):
    print(msg, flush=True)


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec='milliseconds')


def du(path):
    total = 0
    for root, _, names in os.walk(path):
        for n in names:
            try: total += os.stat(os.path.join(root, n)).st_size
            except OSError: pass
    return total


def name_of(mac):
    return NAMES.get(mac, mac)


def nack(sock, addr, miss):
    sock.sendto(b'VPN1' + struct.pack('<H', len(miss)) + struct.pack(f'<{len(miss)}I', *miss), addr)


class Writer:
    """Encodes and writes files on a background thread, so a slow encode never stalls the UDP socket."""
    def __init__(self):
        self.q = queue.Queue(); self.taken = set()
        self.t = threading.Thread(target=self.run, daemon=True); self.t.start()

    def stem(self, mac, t, kind):     # unique <device>/<date>/<HHMMSS>_<kind>[_n], reserved now so later jobs can't collide
        d = datetime.fromtimestamp(t, timezone.utc)
        base = os.path.join(ROOT, name_of(mac), d.strftime('%Y-%m-%d'), d.strftime('%H%M%S') + '_' + kind); s, n = base, 1
        while s in self.taken or os.path.exists(s + '.flac'): n += 1; s = f'{base}_{n}'
        self.taken.add(s); return s

    def put(self, stem, pcm, channels, bits, meta, summary):
        self.q.put((stem, pcm, channels, bits, meta, summary))

    def run(self):
        while (job := self.q.get()) is not None:
            stem, pcm, channels, bits, meta, summary = job
            try:
                os.makedirs(os.path.dirname(stem), exist_ok=True)
                # Re-measured every time (a few thousand files at most), so deleting files frees space without a restart
                if (used := du(ROOT)) + len(pcm) > QUOTA or shutil.disk_usage(ROOT).free < MIN_FREE:
                    log(f'NOT saved, out of space ({used / 2**30:.1f} of {QUOTA / 2**30:.0f} GiB used, '
                        f'{shutil.disk_usage(ROOT).free / 2**30:.0f} GiB free on disk): {summary}'); continue
                subprocess.run(['flac', '--silent', '--verify', '--force-raw-format', '--endian=little', '--sign=signed',
                                f'--channels={channels}', f'--bps={bits}', f'--sample-rate={SR}', '-o', stem + '.flac.part', '-'],
                               input=bytes(pcm), check=True)
                os.replace(stem + '.flac.part', stem + '.flac')
                with open(stem + '.json', 'w') as f: json.dump(meta, f, indent=1)
                log(f'saved {stem}.flac: {summary}')
            except Exception as e:   # one bad file mustn't kill the receiver
                log(f'FAILED to save {stem}.flac ({summary}): {e!r}')
            finally:
                self.taken.discard(stem)

    def close(self):
        self.q.put(None); self.t.join()


class Window:
    def __init__(self, start, end, buf, wake):
        self.start, self.end, self.buf, self.wakes = start, end, buf, [wake]


class Stream:
    def __init__(self, mac, dev_t, seq, sock, addr, writer):
        self.sock, self.addr, self.writer = sock, addr, writer; self.missing_since = None; self.last_nack = 0; self.resent = 0
        self.mac = mac; self.t0 = time.time(); self.dev_t0 = dev_t; self.seq0 = seq
        self.frames = 0; self.next_seq = seq; self.last_dev_t = dev_t; self.last_rx = time.time(); self.pending = {}; self.last_len = None   # frames in the last audio packet written
        # The last few seconds of audio (frames hist_start..frames), the open window, and the gaps and recovered packets
        # that windows' json reports
        self.hist = bytearray(); self.hist_start = 0; self.window = None; self.last_window_end = 0
        self.gaps = []; self.recovered_seqs = set(); self.recovered_at = []; self.seen_wakes = set(); self.windows = 0

    def audio(self, seq, dev_t, payload):
        # Wi-Fi can reorder packets: hold them briefly and write strictly in sequence order.
        if seq < self.next_seq or seq in self.pending: return          # duplicate (e.g. a re-send we no longer need)
        if self.missing_since is not None and seq < max(self.pending, default=seq): self.resent += 1; self.recovered_seqs.add(seq)
        self.pending[seq] = payload; self.last_rx = time.time()
        # max(): a late re-send carries an old device time, and mustn't make the next packet look like a pause (> 1.5 s)
        self.last_dev_t = max(self.last_dev_t, dev_t)
        self.drain(force=False)

    def drain(self, force):
        while self.pending:
            if self.next_seq in self.pending:
                p = self.pending.pop(self.next_seq)
                if self.next_seq in self.recovered_seqs: self.recovered_seqs.discard(self.next_seq); self.recovered_at.append(self.frames)
                self.next_seq += 1; self.missing_since = None
                if isinstance(p, dict): self.on_wake(self.frames, p)   # a wake, at its place in the sequence
                else: self.commit(p); self.last_len = len(p) // FRAME
                continue
            now = time.time()
            if self.missing_since is None: self.missing_since = now
            if not force and now - self.missing_since < WAIT:
                if now - self.last_nack >= NACK_EVERY:   # ask the device to re-send what's missing (it keeps ~8 s)
                    miss = [q for q in range(self.next_seq, max(self.pending)) if q not in self.pending][:128]
                    if miss: nack(self.sock, self.addr, miss); self.last_nack = now
                return
            # still missing after WAIT: fill with silence up to the oldest packet we hold
            first = min(self.pending); missing, how = self.lost_frames(first - self.next_seq, self.pending[first])
            self.gaps.append({'frame': self.frames, 'frames': missing, 'seq_from': self.next_seq, 'seq_to': first, 'fill': how})
            log(f'{name_of(self.mac)}: gap, seq {self.next_seq}..{first - 1} lost, filled {missing} frames of silence')
            self.commit(bytes(missing * FRAME))
            self.next_seq = first; self.missing_since = None

    def lost_frames(self, n, after):
        """Frames in n lost packets, from the 175/81 alternation: the packet before the gap fixes where the run starts,
        the one after checks it. If that check fails, one of the lost packets was a wake packet (no audio).
        Falls back to n full packets if the packets either side aren't the usual halves."""
        b = len(after) // FRAME if isinstance(after, (bytes, bytearray)) else None
        if self.last_len in HALVES:
            for audio in (n, n - 1):
                if audio < 0: break
                s, total = self.last_len, 0
                for _ in range(audio): s = HALVES[s == 175]; total += s
                if b is None: return total, 'pattern, next packet a wake so unchecked'
                if HALVES[s == 175] == b: return total, 'pattern' if audio == n else 'pattern, one lost packet a wake'
        return n * PKT_FRAMES, 'full packets (pattern did not fit)'

    def commit(self, data):
        self.hist += data; self.frames += len(data) // FRAME
        if self.window is not None:
            self.window.buf += data
            if self.frames >= self.window.end: self.flush_window()
        if len(self.hist) > (HIST + 5 * SR) * FRAME: del self.hist[:len(self.hist) - HIST * FRAME]   # trim in batches, not per packet
        self.hist_start = self.frames - len(self.hist) // FRAME
        keep = min(self.hist_start, self.window.start if self.window else self.hist_start)
        self.gaps = [g for g in self.gaps if g['frame'] + g['frames'] > keep]; self.recovered_at = [f for f in self.recovered_at if f >= keep]

    def wake(self, seq, dev_t, model):
        if seq in self.seen_wakes: return                               # duplicate (a re-send we no longer need)
        w = {'model': model, 'device_t_us': dev_t, 'server_t': time.time(), 'seq': seq}
        log(f'{name_of(self.mac)}: wake word {model}')
        self.seen_wakes.add(seq); self.last_rx = time.time()
        if seq >= self.next_seq:
            self.pending[seq] = w; self.drain(force=False); return   # wake packets use a sequence number too
        # Arrived late: after its slot was filled with silence (place it where its packet would have been), or just
        # before the packet that started this stream (place it at the start)
        g = next((g for g in self.gaps if g['seq_from'] <= seq < g['seq_to']), None)
        if g is not None: self.on_wake(g['frame'] + (seq - g['seq_from']) * PKT_FRAMES, {**w, 'late': True})
        elif seq < self.seq0: self.on_wake(0, {**w, 'late': True})
        else: log(f'{name_of(self.mac)}: late wake {model} (seq {seq}) too old to place, not saved')

    def on_wake(self, at, w):
        # A wake is normally at the newest frame. Only a late one (see wake()) can be earlier, even before the open window.
        if at < max(self.last_window_end, self.hist_start):
            log(f'{name_of(self.mac)}: late wake {w["model"]} falls in an already saved window or before the buffer, not saved'); return
        win, start = self.window, max(at - PRE, self.last_window_end, self.hist_start)
        if win is not None:                                  # inside the open window: extend it rather than overlap
            if start < win.start:                            # a late wake's pre-roll starts earlier (and is still buffered)
                win.buf[:0] = self.hist[(start - self.hist_start) * FRAME:(win.start - self.hist_start) * FRAME]; win.start = start
            win.end = max(win.end, min(at + POST, win.start + MAX_WINDOW)); win.wakes.append({**w, 'frame': at}); return
        self.window = Window(start, at + POST, bytearray(self.hist[(start - self.hist_start) * FRAME:]), {**w, 'frame': at})
        if self.frames >= self.window.end: self.flush_window()

    def flush_window(self, truncated=False):
        win, self.window = self.window, None
        end = min(win.end, self.frames); n = end - win.start
        self.last_window_end = end
        if n <= 0: return
        win.wakes.sort(key=lambda w: w['frame']); first = win.wakes[0]
        gaps = [{'offset_frames': max(g['frame'], win.start) - win.start,
                 'frames': min(g['frame'] + g['frames'], end) - max(g['frame'], win.start),
                 'lost_seq_from': g['seq_from'], 'lost_seq_to': g['seq_to'] - 1}
                for g in self.gaps if g['frame'] < end and g['frame'] + g['frames'] > win.start]
        wakes = [{'model': w['model'], 'server_t': w['server_t'], 'device_t_us': w['device_t_us'], 'seq': w['seq'],
                  'offset_frames': w['frame'] - win.start, 'offset_s': round((w['frame'] - win.start) / SR, 4),
                  **({'late': True} if w.get('late') else {})} for w in win.wakes]
        t = min(w['server_t'] for w in win.wakes)
        meta = {'kind': 'wake', 'device': name_of(self.mac), 'mac': self.mac,
                'model': first['model'], 'server_t': first['server_t'], 'server_time': iso(first['server_t']),
                'device_t_us': first['device_t_us'],
                'wake_offset_frames': wakes[0]['offset_frames'], 'wake_offset_s': wakes[0]['offset_s'],
                'wakes': wakes, 'sample_rate': SR, 'channels': 2, 'bits': 32, 'frames': n, 'seconds': round(n / SR, 4),
                'truncated': truncated or end < win.end,
                'gaps': gaps, 'filled_frames': sum(g['frames'] for g in gaps),
                'recovered_packets': sum(1 for f in self.recovered_at if win.start <= f < end),
                'stream': {'server_t': self.t0, 'device_t_us': self.dev_t0, 'first_seq': self.seq0, 'window_start_frame': win.start}}
        stem = self.writer.stem(self.mac, t, 'wake')
        self.writer.put(stem, win.buf[:n * FRAME], 2, 32, meta,
                        f'{n / SR:.1f} s, {len(wakes)} wake(s), wake at {wakes[0]["offset_s"]:.2f} s, '
                        f'{meta["filled_frames"]} frames filled, {meta["recovered_packets"]} recovered'
                        + (', truncated' if meta['truncated'] else ''))
        self.windows += 1

    def close(self):
        self.drain(force=True)
        if self.window is not None: self.flush_window(truncated=True)
        log(f'{name_of(self.mac)}: stream ended ({self.frames / SR:.0f} s, {self.windows} window(s), {self.resent} packets recovered)')


class Capture:
    """A wake captured outside rig sessions: 3 s before + 3 s after the wake, the wake word model's input (16-bit mono)."""
    def __init__(self, mac, cap_id, model, dev_t, seq=None, sock=None, addr=None):
        self.mac, self.cap_id, self.model, self.dev_t, self.t0, self.parts = mac, cap_id, model, dev_t, time.time(), {}
        self.seq0, self.seq1, self.seqs, self.sock, self.addr, self.deadline, self.last_nack, self.resent = seq, None, set(), sock, addr, None, 0, 0
    def add(self, off, pcm, seq=None):
        if seq is not None:
            if self.deadline is not None and seq not in self.seqs: self.resent += 1
            self.seqs.add(seq)
        self.parts[off] = pcm
    def missing_seqs(self):   # capture packets are numbered consecutively from the start packet to the end packet (no stream in between)
        if self.seq0 is None or self.seq1 is None: return []
        return [q for q in range(self.seq0 + 1, self.seq1) if q not in self.seqs][:128]
    def end(self, seq):       # end packet seen: ask for lost packets (the device keeps ~8 s) and wait up to 1.5 s for them
        self.seq1 = seq; self.deadline = time.time() + 1.5
    def poll(self, now):      # True when ready to write
        miss = self.missing_seqs()
        if not miss or now >= self.deadline: return True
        if now - self.last_nack >= 0.3 and self.sock is not None:
            nack(self.sock, self.addr, miss); self.last_nack = now
        return False
    def close(self, writer):
        if not self.parts: return
        start = min(self.parts); end = max(o + len(p) // 2 for o, p in self.parts.items())
        x = bytearray((end - start) * 2)
        for o, p in self.parts.items(): x[(o - start) * 2:(o - start) * 2 + len(p)] = p
        missing = (end - start) - sum(len(p) // 2 for p in self.parts.values())   # samples (a lost first packet also shortens the clip)
        gaps, at = [], start
        for o in sorted(self.parts):
            if o > at: gaps.append({'offset_samples': at - start, 'samples': o - at})
            at = max(at, o + len(self.parts[o]) // 2)
        meta = {'kind': 'capture', 'device': name_of(self.mac), 'mac': self.mac, 'model': self.model, 'capture_id': self.cap_id,
                'server_t': self.t0, 'server_time': iso(self.t0), 'device_t_us': self.dev_t,
                'wake_offset_samples': -start, 'wake_offset_s': round(-start / SR, 4),
                'sample_rate': SR, 'channels': 1, 'bits': 16, 'samples': end - start, 'seconds': round((end - start) / SR, 2),
                'source': 'wake word model input: I2S channel 1 >> 16',
                'gain': 1, 'laptop_gain': CAPTURE_GAIN_LAPTOP,   # laptop files = clip(x * laptop_gain, -32768, 32767)
                'complete': self.seq1 is not None, 'missing_samples': int(missing), 'gaps': gaps,
                'recovered_packets': self.resent, 'unrecovered_packets': len(self.missing_seqs())}
        writer.put(writer.stem(self.mac, self.t0, 'capture'), x, 1, 16, meta,
                   f'capture ({self.model}), {(end - start) / SR:.1f} s, {missing} samples missing, {self.resent} recovered')


def main():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)   # ride out a busy moment without dropping packets
    s.bind(('0.0.0.0', PORT)); s.settimeout(0.1)
    writer = Writer(); streams = {}; caps = {}
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT): signal.signal(sig, lambda *_: stop.set())
    log(f'listening on udp {PORT}, saving to {ROOT}')
    while not stop.is_set():
        try:
            data, addr = s.recvfrom(4096)
        except (socket.timeout, InterruptedError):
            data = None
        now = time.time()
        for mac in [m for m, st in streams.items() if now - st.last_rx > 5]:
            streams.pop(mac).close()
        for st_ in streams.values(): st_.drain(force=False)
        for k in [k for k, c in caps.items() if now - c.t0 > 15 or (c.deadline is not None and c.poll(now))]: caps.pop(k).close(writer)   # done (or end packet lost)
        if not data or len(data) < 24: continue
        magic = data[:4]; seq, dev_t = struct.unpack('<IQ', data[4:16]); mac = data[16:22].hex()
        if magic in (b'VPS1', b'VPC1', b'VPE1'):                                              # wake capture, not a stream
            if len(data) < 28: continue
            cid = struct.unpack('<I', data[24:28])[0]; k = (mac, cid)
            if magic == b'VPS1' and k not in caps: caps[k] = Capture(mac, cid, data[28:].decode(errors='replace'), dev_t, seq, s, addr); log(f'{name_of(mac)}: wake ({caps[k].model}), capturing')
            elif magic == b'VPC1' and k in caps and len(data) >= 32: caps[k].add(struct.unpack('<i', data[28:32])[0], data[32:], seq)
            elif magic == b'VPE1' and k in caps: caps[k].end(seq)
            continue
        if magic not in (b'VPR1', b'VPW1'): continue
        st = streams.get(mac)
        if st is not None and (seq + 512 < st.next_seq or dev_t > st.last_dev_t + 1_500_000):
            # device restarted its stream (sequence back near 0), or it paused and resumed (its clock jumped > 1.5 s with no
            # sequence gap): start afresh, or the pause would silently vanish from the audio and shift everything after it
            log(f'{name_of(mac)}: stream restarted by device'); streams.pop(mac).close(); st = None
        if st is None:
            st = streams[mac] = Stream(mac, dev_t, seq, s, addr, writer); log(f'{name_of(mac)} ({addr[0]}): stream started')
        if magic == b'VPR1': st.audio(seq, dev_t, data[24:])
        else: st.wake(seq, dev_t, data[24:].decode(errors='replace'))
    log('stopping: saving open windows and captures')
    for st_ in streams.values(): st_.close()
    for c in caps.values(): c.close(writer)
    writer.close(); log('stopped')


if __name__ == '__main__':
    main()
