import { parseBlock, readSse } from './sse';
import type { StreamEvent } from './types';

function streamOf(...chunks: string[]) {
  const enc = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(c) {
      chunks.forEach((ch) => c.enqueue(enc.encode(ch)));
      c.close();
    },
  });
}

describe('sse', () => {
  it('parses a data block', () => {
    expect(parseBlock('event: x\ndata: {"type":"token","text":"hi"}')).toEqual({ type: 'token', text: 'hi' });
  });

  it('ignores malformed blocks', () => {
    expect(parseBlock('data: not-json')).toBeNull();
    expect(parseBlock(': keep-alive')).toBeNull();
  });

  it('reassembles events split across chunks', async () => {
    const out: StreamEvent[] = [];
    for await (const e of readSse(streamOf('data: {"type":"stage","sta', 'ge":"grading"}\n\ndata: {"type":"token","text":"a"}\r\n\r\n'))) {
      out.push(e);
    }
    expect(out).toEqual([
      { type: 'stage', stage: 'grading' },
      { type: 'token', text: 'a' },
    ]);
  });
});
