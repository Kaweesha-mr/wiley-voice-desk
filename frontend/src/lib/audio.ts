/** Mic capture (16 kHz PCM16) and playback (24 kHz PCM16) helpers. */

export const INPUT_SAMPLE_RATE = 16000;
export const OUTPUT_SAMPLE_RATE = 24000;

function downsampleTo16k(float32: Float32Array, inputRate: number): Int16Array {
  if (inputRate === INPUT_SAMPLE_RATE) {
    const out = new Int16Array(float32.length);
    for (let i = 0; i < float32.length; i++) {
      const s = Math.max(-1, Math.min(1, float32[i]));
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return out;
  }
  const ratio = inputRate / INPUT_SAMPLE_RATE;
  const newLen = Math.floor(float32.length / ratio);
  const out = new Int16Array(newLen);
  for (let i = 0; i < newLen; i++) {
    const idx = Math.floor(i * ratio);
    const s = Math.max(-1, Math.min(1, float32[idx] ?? 0));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

export function pcm16ToBase64(pcm: Int16Array): string {
  const bytes = new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]!);
  return btoa(binary);
}

export function base64ToInt16(b64: string): Int16Array {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Int16Array(bytes.buffer);
}

export class MicCapture {
  private stream: MediaStream | null = null;
  private audioCtx: AudioContext | null = null;
  private processor: ScriptProcessorNode | null = null;
  private source: MediaStreamAudioSourceNode | null = null;

  async start(onChunk: (pcm16: Int16Array) => void): Promise<void> {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    this.audioCtx = new AudioContext();
    this.source = this.audioCtx.createMediaStreamSource(this.stream);
    this.processor = this.audioCtx.createScriptProcessor(4096, 1, 1);
    this.processor.onaudioprocess = (ev) => {
      const input = ev.inputBuffer.getChannelData(0);
      const pcm = downsampleTo16k(input, this.audioCtx!.sampleRate);
      onChunk(pcm);
    };
    // Keep the processor graph alive without routing mic to speakers
    const mute = this.audioCtx.createGain();
    mute.gain.value = 0;
    this.source.connect(this.processor);
    this.processor.connect(mute);
    mute.connect(this.audioCtx.destination);
  }

  async stop(): Promise<void> {
    this.processor?.disconnect();
    this.source?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    await this.audioCtx?.close();
    this.processor = null;
    this.source = null;
    this.stream = null;
    this.audioCtx = null;
  }
}

export class PcmPlayer {
  private ctx: AudioContext | null = null;
  private nextTime = 0;

  private ensureCtx(): AudioContext {
    if (!this.ctx) {
      this.ctx = new AudioContext({ sampleRate: OUTPUT_SAMPLE_RATE });
      this.nextTime = this.ctx.currentTime;
    }
    return this.ctx;
  }

  async resume(): Promise<void> {
    const ctx = this.ensureCtx();
    if (ctx.state === "suspended") await ctx.resume();
  }

  enqueueBase64(b64: string): void {
    const pcm = base64ToInt16(b64);
    const ctx = this.ensureCtx();
    const float = new Float32Array(pcm.length);
    for (let i = 0; i < pcm.length; i++) float[i] = pcm[i]! / 0x8000;
    const buffer = ctx.createBuffer(1, float.length, OUTPUT_SAMPLE_RATE);
    buffer.copyToChannel(float, 0);
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(ctx.destination);
    const startAt = Math.max(ctx.currentTime + 0.02, this.nextTime);
    source.start(startAt);
    this.nextTime = startAt + buffer.duration;
  }

  /** True while queued agent audio is still playing (or ended less than tailMs ago). */
  isPlaying(tailMs = 0): boolean {
    if (!this.ctx) return false;
    return this.ctx.currentTime * 1000 < this.nextTime * 1000 + tailMs;
  }

  /**
   * Browser TTS was removed — it sounded like a second "system" voice over Nova Sonic.
   * Thinking cues ("mmm") come from the agent voice via the system prompt instead.
   */
  speakFiller(_text: string): void {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }

  /** Hard-stop any leftover browser speech when Nova audio arrives. */
  stopBrowserSpeech(): void {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }

  async close(): Promise<void> {
    this.stopBrowserSpeech();
    await this.ctx?.close();
    this.ctx = null;
    this.nextTime = 0;
  }
}
