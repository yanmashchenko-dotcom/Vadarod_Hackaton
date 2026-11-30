/** Инкрементальный разбор NDJSON: куски потока → целые JSON-объекты. */
export class NdjsonParser<T = unknown> {
  private buffer = '';

  push(chunk: string): T[] {
    this.buffer += chunk;
    const lines = this.buffer.split('\n');
    this.buffer = lines.pop() ?? '';
    return lines.filter((l) => l.trim()).map((l) => JSON.parse(l) as T);
  }

  flush(): T[] {
    const rest = this.buffer.trim();
    this.buffer = '';
    return rest ? [JSON.parse(rest) as T] : [];
  }
}

/** Потоковый декодер UTF-8 (если в среде нет TextDecoder). Корректно склеивает символы на границе кусков. */
export class Utf8StreamDecoder {
  private pending: number[] = [];
  private native = typeof TextDecoder !== 'undefined' ? new TextDecoder('utf-8') : null;

  decode(bytes: Uint8Array): string {
    if (this.native) return this.native.decode(bytes, { stream: true });
    const all = [...this.pending, ...Array.from(bytes)];
    let out = '';
    let i = 0;
    while (i < all.length) {
      const b = all[i];
      const len = b < 0x80 ? 1 : b >= 0xf0 ? 4 : b >= 0xe0 ? 3 : b >= 0xc0 ? 2 : 1;
      if (i + len > all.length) break;
      let cp = len === 1 ? b : b & (0xff >> (len + 1));
      for (let j = 1; j < len; j++) cp = (cp << 6) | (all[i + j] & 0x3f);
      out += String.fromCodePoint(cp);
      i += len;
    }
    this.pending = all.slice(i);
    return out;
  }
}
