package com.touchlink.app

import android.annotation.SuppressLint
import android.media.MediaCodec
import android.media.MediaFormat
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.MotionEvent
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.Button
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.util.concurrent.LinkedBlockingQueue
import kotlin.concurrent.thread
import kotlin.math.abs

class StreamActivity : AppCompatActivity(), SurfaceHolder.Callback {

    companion object {
        private const val VIDEO_PORT = 9998
        private const val INPUT_PORT = 9999

        private const val EVT_MOVE: Byte = 0
        private const val EVT_DOWN: Byte = 1
        private const val EVT_UP: Byte = 2
        private const val EVT_RIGHT_CLICK: Byte = 3
        private const val EVT_SCROLL: Byte = 4
    }

    private lateinit var surfaceView: SurfaceView
    private lateinit var tvOverlay: TextView
    private lateinit var btnClose: Button
    private lateinit var edgeBar: View
    private lateinit var btnEdgeHandle: TextView
    private var edgeExpanded = false
    private val autoHideEdgeRunnable = Runnable { collapseEdgeBar() }

    private var host: String = ""
    @Volatile private var running = false
    @Volatile private var surfaceReady = false

    private var videoSocket: Socket? = null
    private var inputSocket: Socket? = null
    private var inputOut: OutputStream? = null
    private var codec: MediaCodec? = null

    private val inputQueue = LinkedBlockingQueue<ByteArray>(512)

    private var streamW = 1920
    private var streamH = 1080

    // True Tablet Touch Mode:
    // - 1-finger tap      -> Left Click at exact spot
    // - 1-finger swipe    -> Smooth scroll (like a phone/tablet!)
    // - Long-press (0.5s) -> Right Click (Copy / Paste menu)
    // - 2-finger tap      -> Right Click
    private val mainHandler = Handler(Looper.getMainLooper())
    private var downX = 0f
    private var downY = 0f
    private var isScrolling = false
    private var longPressTriggered = false
    private var twoFingerActive = false
    private var lastScrollY = 0f
    private var lastScrollX = 0f
    private val longPressRunnable = Runnable {
        if (!twoFingerActive && !isScrolling) {
            longPressTriggered = true
            val (nx, ny) = mapToNorm(downX, downY)
            sendEvent(EVT_RIGHT_CLICK, nx, ny, 0, 0)
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(R.layout.activity_stream)
        enterFullscreen()

        host = intent.getStringExtra("host") ?: "192.168.137.1"
        surfaceView = findViewById(R.id.surfaceView)
        tvOverlay = findViewById(R.id.tvOverlay)
        btnClose = findViewById(R.id.btnClose)
        edgeBar = findViewById(R.id.edgeBar)
        btnEdgeHandle = findViewById(R.id.btnEdgeHandle)

        btnClose.setOnClickListener { finish() }
        btnEdgeHandle.setOnClickListener {
            if (edgeExpanded) collapseEdgeBar() else expandEdgeBar()
        }
        // Start tucked neatly against the right edge
        edgeBar.post { collapseEdgeBar(instant = true) }

        surfaceView.holder.addCallback(this)

        surfaceView.setOnTouchListener { _, ev ->
            handleTouch(ev)
            true
        }
    }

    private fun expandEdgeBar() {
        edgeExpanded = true
        btnEdgeHandle.text = "›"
        btnEdgeHandle.alpha = 0.9f
        edgeBar.animate().translationX(0f).setDuration(220).start()
        mainHandler.removeCallbacks(autoHideEdgeRunnable)
        mainHandler.postDelayed(autoHideEdgeRunnable, 3200)
    }

    private fun collapseEdgeBar(instant: Boolean = false) {
        edgeExpanded = false
        mainHandler.removeCallbacks(autoHideEdgeRunnable)
        btnEdgeHandle.text = "‹"
        btnEdgeHandle.alpha = 0.5f
        val hideOffset = (edgeBar.width - btnEdgeHandle.width).coerceAtLeast(0).toFloat()
        if (instant) {
            edgeBar.translationX = hideOffset
        } else {
            edgeBar.animate().translationX(hideOffset).setDuration(220).start()
        }
    }

    private fun enterFullscreen() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            window.insetsController?.let {
                it.hide(WindowInsets.Type.statusBars() or WindowInsets.Type.navigationBars())
                it.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = (
                View.SYSTEM_UI_FLAG_FULLSCREEN
                    or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                )
        }
    }

    override fun surfaceCreated(holder: SurfaceHolder) {
        surfaceReady = true
        if (!running) {
            running = true
            startInputLoop()
            startVideoLoop(holder)
        }
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {}

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        surfaceReady = false
        stopAll()
    }

    override fun onDestroy() {
        super.onDestroy()
        stopAll()
    }

    private fun stopAll() {
        running = false
        mainHandler.removeCallbacks(longPressRunnable)
        mainHandler.removeCallbacks(autoHideEdgeRunnable)
        try { videoSocket?.close() } catch (_: Exception) {}
        try { inputSocket?.close() } catch (_: Exception) {}
        try { codec?.stop() } catch (_: Exception) {}
        try { codec?.release() } catch (_: Exception) {}
        codec = null
    }

    private fun setStatus(msg: String, visible: Boolean = true) {
        runOnUiThread {
            tvOverlay.text = msg
            tvOverlay.visibility = if (visible) View.VISIBLE else View.GONE
        }
    }

    private fun mapToNorm(vx: Float, vy: Float): Pair<Int, Int> {
        val vw = surfaceView.width.coerceAtLeast(1)
        val vh = surfaceView.height.coerceAtLeast(1)
        val nx = ((vx / vw) * 65535f).toInt().coerceIn(0, 65535)
        val ny = ((vy / vh) * 65535f).toInt().coerceIn(0, 65535)
        return nx to ny
    }

    private fun sendEvent(type: Byte, nx: Int, ny: Int, dx: Int, dy: Int) {
        val bb = ByteBuffer.allocate(9)
        bb.put(type)
        bb.putShort(nx.toShort())
        bb.putShort(ny.toShort())
        bb.putShort(dx.toShort())
        bb.putShort(dy.toShort())
        inputQueue.offer(bb.array())
    }

    private fun handleTouch(ev: MotionEvent) {
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                twoFingerActive = false
                longPressTriggered = false
                isScrolling = false
                downX = ev.x
                downY = ev.y
                lastScrollY = ev.y
                lastScrollX = ev.x
                mainHandler.postDelayed(longPressRunnable, 480)
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                mainHandler.removeCallbacks(longPressRunnable)
                if (ev.pointerCount == 2) {
                    twoFingerActive = true
                    lastScrollY = (ev.getY(0) + ev.getY(1)) / 2f
                    lastScrollX = (ev.getX(0) + ev.getX(1)) / 2f
                }
            }
            MotionEvent.ACTION_MOVE -> {
                if (longPressTriggered) return
                val curY = if (twoFingerActive && ev.pointerCount >= 2) (ev.getY(0) + ev.getY(1)) / 2f else ev.y
                val curX = if (twoFingerActive && ev.pointerCount >= 2) (ev.getX(0) + ev.getX(1)) / 2f else ev.x
                val dyTotal = abs(curY - downY)
                val dxTotal = abs(curX - downX)

                if (!isScrolling && (dyTotal > 18f || dxTotal > 18f)) {
                    mainHandler.removeCallbacks(longPressRunnable)
                    isScrolling = true
                    // Position cursor at touch point so scrolling affects the window under your finger
                    val (nx, ny) = mapToNorm(downX, downY)
                    sendEvent(EVT_MOVE, nx, ny, 0, 0)
                }

                if (isScrolling) {
                    val deltaY = curY - lastScrollY
                    val deltaX = curX - lastScrollX
                    if (abs(deltaY) > 3f || abs(deltaX) > 3f) {
                        val wheelY = (deltaY * 3.0f).toInt().coerceIn(-360, 360)
                        val wheelX = (-deltaX * 3.0f).toInt().coerceIn(-360, 360)
                        sendEvent(EVT_SCROLL, 0, 0, wheelX, wheelY)
                        lastScrollY = curY
                        lastScrollX = curX
                    }
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                mainHandler.removeCallbacks(longPressRunnable)
                if (!longPressTriggered && !isScrolling) {
                    val (nx, ny) = mapToNorm(ev.x, ev.y)
                    if (twoFingerActive) {
                        // Quick 2-finger tap -> Right Click (Copy/Paste menu)
                        sendEvent(EVT_RIGHT_CLICK, nx, ny, 0, 0)
                    } else {
                        // Clean single tap -> Left Click at exact spot
                        sendEvent(EVT_DOWN, nx, ny, 0, 0)
                        sendEvent(EVT_UP, nx, ny, 0, 0)
                    }
                }
                isScrolling = false
                twoFingerActive = false
            }
        }
    }

    private fun startInputLoop() {
        thread(name = "TouchLink-Input") {
            while (running) {
                try {
                    val sock = Socket()
                    sock.tcpNoDelay = true
                    sock.connect(InetSocketAddress(host, INPUT_PORT), 4000)
                    inputSocket = sock
                    inputOut = sock.getOutputStream()

                    while (running) {
                        val pkt = inputQueue.take()
                        inputOut?.write(pkt)
                        inputOut?.flush()
                    }
                } catch (_: Exception) {
                    try { inputSocket?.close() } catch (_: Exception) {}
                    if (running) Thread.sleep(1000)
                }
            }
        }
    }

    private fun startVideoLoop(holder: SurfaceHolder) {
        thread(name = "TouchLink-Video") {
            try {
                setStatus("Connecting to $host:$VIDEO_PORT...")
                val sock = Socket()
                sock.tcpNoDelay = true
                sock.receiveBufferSize = 512 * 1024
                sock.connect(InetSocketAddress(host, VIDEO_PORT), 5000)
                videoSocket = sock

                val dis = DataInputStream(BufferedInputStream(sock.getInputStream(), 65536))
                streamW = dis.readInt()
                streamH = dis.readInt()
                val fps = dis.readInt()

                setStatus("Starting hardware decoder (${streamW}x${streamH}@${fps})...")

                val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, streamW, streamH)
                format.setInteger(MediaFormat.KEY_FRAME_RATE, fps)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    format.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
                }
                format.setInteger(MediaFormat.KEY_PRIORITY, 0) // Realtime priority

                val decoder = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
                decoder.configure(format, holder.surface, null, 0)
                decoder.start()
                codec = decoder

                // Hide overlay once decoding starts
                setStatus("", false)

                // Separate drain thread for minimum latency
                val drainThread = thread(name = "TouchLink-Drain") {
                    val info = MediaCodec.BufferInfo()
                    while (running) {
                        try {
                            val outIdx = decoder.dequeueOutputBuffer(info, 10000)
                            if (outIdx >= 0) {
                                decoder.releaseOutputBuffer(outIdx, true)
                            }
                        } catch (_: Exception) {
                            break
                        }
                    }
                }

                // Read Annex-B NAL units from TCP stream and feed directly into MediaCodec
                val readBuf = ByteArray(65536)
                var acc = ByteArray(0)
                val nalQueue = ArrayList<ByteArray>(8)

                while (running) {
                    val n = dis.read(readBuf)
                    if (n <= 0) break

                    val merged = ByteArray(acc.size + n)
                    System.arraycopy(acc, 0, merged, 0, acc.size)
                    System.arraycopy(readBuf, 0, merged, acc.size, n)

                    val startPositions = findStartCodes(merged)
                    if (startPositions.size >= 2) {
                        for (i in 0 until startPositions.size - 1) {
                            val s = startPositions[i]
                            val e = startPositions[i + 1]
                            val nal = merged.copyOfRange(s, e)
                            feedDecoder(decoder, nal)
                        }
                        acc = merged.copyOfRange(startPositions.last(), merged.size)
                    } else {
                        acc = merged
                        // Prevent unbounded growth if a single frame is huge
                        if (acc.size > 2 * 1024 * 1024) {
                            feedDecoder(decoder, acc)
                            acc = ByteArray(0)
                        }
                    }
                }

                drainThread.interrupt()
            } catch (e: Exception) {
                if (running) {
                    setStatus("Connection error: ${e.message}\nTap X to return.")
                }
            }
        }
    }

    private fun findStartCodes(data: ByteArray): List<Int> {
        val list = ArrayList<Int>(8)
        var i = 0
        val limit = data.size - 3
        while (i < limit) {
            if (data[i].toInt() == 0 && data[i + 1].toInt() == 0) {
                if (data[i + 2].toInt() == 1) {
                    list.add(i)
                    i += 3
                    continue
                } else if (i + 3 < data.size && data[i + 2].toInt() == 0 && data[i + 3].toInt() == 1) {
                    list.add(i)
                    i += 4
                    continue
                }
            }
            i++
        }
        return list
    }

    private fun feedDecoder(decoder: MediaCodec, nal: ByteArray) {
        if (!running || nal.isEmpty()) return
        try {
            // Never silently drop H.264 NAL units (dropping a frame causes visual glitches)
            var inIdx = -1
            while (running && inIdx < 0) {
                inIdx = decoder.dequeueInputBuffer(20000)
            }
            if (inIdx < 0 || !running) return
            val buf = decoder.getInputBuffer(inIdx) ?: return
            buf.clear()
            if (nal.size <= buf.remaining()) {
                buf.put(nal)
                val nalType = getNalType(nal)
                val flags = if (nalType == 7 || nalType == 8) MediaCodec.BUFFER_FLAG_CODEC_CONFIG else 0
                decoder.queueInputBuffer(inIdx, 0, nal.size, System.nanoTime() / 1000L, flags)
            } else {
                // Re-queue empty buffer cleanly so MediaCodec doesn't stall
                decoder.queueInputBuffer(inIdx, 0, 0, System.nanoTime() / 1000L, 0)
            }
        } catch (_: Exception) {
        }
    }

    private fun getNalType(nal: ByteArray): Int {
        if (nal.size < 5) return -1
        return if (nal[2].toInt() == 1) {
            nal[3].toInt() and 0x1F
        } else if (nal[3].toInt() == 1) {
            nal[4].toInt() and 0x1F
        } else {
            -1
        }
    }
}
