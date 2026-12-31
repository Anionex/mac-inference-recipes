import type { SessionSettings } from './types';
import { getLang, t } from '../i18n';
import {
  SYSTEM_PREFIX_EN_GENERAL, SYSTEM_PREFIX_EN_NO_THINK,
  SYSTEM_PREFIX_ZH_THINK, SYSTEM_PREFIX_ZH_NO_THINK,
  withVideoSlot,
} from '../../../shared/core/system-prefixes.js';

export type Generation = { decode_mode?: 'sampling' | 'greedy'; temperature?: number; top_p?: number; top_k?: number; seed?: number };
export function connectionMessage(message:string) {
  if (/session_busy/.test(message)) return t('本机模型正在处理另一段会话。请先结束该会话，再重试。');
  if (/engine_unavailable|engine_disconnected|WebSocket (connection failed|closed before)/i.test(message))
    return t('无法连接本机推理服务，请检查启动窗口。');
  if (/missing_session_init|invalid_input|input_mode_error/.test(message))
    return t('本机模型未接受这次输入，请核对画面来源和参数。');
  return message;
}
export function engineConfig(s: SessionSettings) {
  const config = s.localGeneration;
  return config && Object.keys(config).length ? { config } : {};
}
export function localPrefix(think: boolean, video: boolean) {
  const text = getLang() === 'en'
    ? think ? SYSTEM_PREFIX_EN_GENERAL : SYSTEM_PREFIX_EN_NO_THINK
    : think ? SYSTEM_PREFIX_ZH_THINK : SYSTEM_PREFIX_ZH_NO_THINK;
  return video ? withVideoSlot(text) : text;
}
export function proactivePrompt(text: string, settings: SessionSettings, video: boolean) {
  if (!settings.localProactive) return text;
  const extra = getLang() === 'en'
    ? video ? 'Briefly mention important new changes in the scene without waiting to be asked. Avoid repeating yourself or talking over the user.'
            : 'When an appropriate moment arises, proactively offer one brief suggestion or follow-up. Avoid repeating yourself or talking over the user.'
    : video ? '主动关注画面。出现重要新变化时，即使用户没有提问，也简短提醒一次。不要重复提醒，不要打断用户。'
            : '在自然的停顿中，适时主动提出简短的建议或追问。不要重复，不要打断用户。';
  return text + '\n' + extra;
}

/** Explicit barge-in only. Synthesized audio may follow the boundary of its unit. */
export class ReplyPlayback {
  private latest = -1;
  private discardedThrough = -1;
  private open = false;
  private cutting = false;
  private waiting = false;

  interrupt() {
    this.waiting = true;
    this.cutting = this.open;
    this.discardedThrough = this.latest;
  }
  acknowledge() {
    const manual = this.waiting;
    this.waiting = false;
    return manual;
  }
  end(index?: number) {
    if (index !== undefined && index < this.latest) return;
    this.latest = index ?? this.latest;
    if (this.cutting) this.discardedThrough = this.latest;
    this.open = false;
    this.cutting = false;
  }
  allow(index?: number) {
    if (index !== undefined && index <= this.discardedThrough) return false;
    if (index === undefined || index > this.latest) {
      this.latest = index ?? this.latest;
      this.open = true;
    }
    return !this.cutting;
  }
}
