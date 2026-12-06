package com.jarvisos.livepcm

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.os.SystemClock
import android.util.Base64
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.ArrayDeque
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class LivePcmModule : Module() {
  private val lock = Any()
  private val frames = ArrayDeque<ShortArray>()
  private val worker = Executors.newSingleThreadScheduledExecutor()
  private var track: AudioTrack? = null
  private var rate = 0
  private var offset = 0
  private var queued = 0
  private var samplesWritten = 0L
  private var scheduled = false
  private var turnEnded = false
  private var failed = false
  private var lastProgressMs = 0L
  private var lastPlayed = 0L

  override fun definition() = ModuleDefinition {
    Name("JarvisLivePcm")
    Function("enqueue") { encoded: String, sampleRate: Int ->
      synchronized(lock) {
        require(!failed && sampleRate in 8000..48000 && encoded.length <= 700_000)
        val pcm = Base64.decode(encoded, Base64.DEFAULT)
        require(pcm.isNotEmpty() && pcm.size % 2 == 0 && queued + pcm.size / 2 <= 1_048_576)
        val samples = ShortArray(pcm.size / 2)
        ByteBuffer.wrap(pcm).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(samples)
        require(rate == 0 || rate == sampleRate)
        rate = sampleRate
        turnEnded = false
        frames.add(samples)
        queued += samples.size
        scheduleLocked(0)
        true
      }
    }
    Function("finish") {
      synchronized(lock) {
        turnEnded = true
        if (queued > 0 || track != null) scheduleLocked(0)
      }
    }
    Function("status") {
      synchronized(lock) {
        if (failed) -1
        else if (queued > 0 || samplesWritten > playedFrames()) 1
        else 0
      }
    }
    Function("cancel") { synchronized(lock) { clearLocked(); failed = false } }
    OnDestroy {
      synchronized(lock) { clearLocked() }
      worker.shutdownNow()
    }
  }

  private fun playedFrames(): Long = (track?.playbackHeadPosition ?: 0).toLong() and 0xffffffffL

  private fun scheduleLocked(delayMs: Long) {
    if (!scheduled && !worker.isShutdown) {
      scheduled = true
      worker.schedule({ pump() }, delayMs, TimeUnit.MILLISECONDS)
    }
  }

  private fun pump() {
    synchronized(lock) {
      scheduled = false
      val played = playedFrames()
      val now = SystemClock.uptimeMillis()
      if (played != lastPlayed || lastProgressMs == 0L) {
        lastProgressMs = now
        lastPlayed = played
      }
      if (track != null && now - lastProgressMs > 5_000 &&
          (queued > 0 || samplesWritten > played)) {
        clearLocked()
        failed = true
        return
      }
      if (queued == 0) {
        if (turnEnded && track != null) {
          if (played >= samplesWritten) clearLocked()
          else scheduleLocked(12)
        }
        return
      }
      // Start after about 120 ms of audio to absorb small timing variations.
      if (track == null && queued < rate * 12 / 100 && !turnEnded) return
      try {
        val player = track ?: createTrack(rate).also { track = it; it.play() }
        val block = checkNotNull(frames.peek())
        val written = player.write(block, offset, block.size - offset, AudioTrack.WRITE_NON_BLOCKING)
        check(written >= 0)
        if (written > 0) {
          lastProgressMs = now
          offset += written
          queued -= written
          samplesWritten += written
          if (offset == block.size) {
            frames.remove()
            offset = 0
          }
        }
        if (queued > 0 || turnEnded) scheduleLocked(if (written == 0) 12 else 0)
      } catch (_: RuntimeException) {
        clearLocked()
        failed = true
      }
    }
  }

  private fun createTrack(rate: Int): AudioTrack {
    val min = AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
    check(min > 0)
    return AudioTrack.Builder()
      .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
      .setAudioFormat(AudioFormat.Builder().setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
        .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
      .setBufferSizeInBytes(maxOf(min * 2, rate / 2))
      .setTransferMode(AudioTrack.MODE_STREAM)
      .build().also {
        if (it.state != AudioTrack.STATE_INITIALIZED) { it.release(); error("PCM output unavailable") }
      }
  }

  private fun clearLocked() {
    track?.let { player ->
      runCatching { player.pause() }
      runCatching { player.flush() }
      runCatching { player.release() }
    }
    track = null
    frames.clear()
    queued = 0
    offset = 0
    samplesWritten = 0
    rate = 0
    lastPlayed = 0
    lastProgressMs = 0
    turnEnded = false
  }
}
