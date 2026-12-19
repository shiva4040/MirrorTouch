package com.touchlink.app

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.MediaCodec
import android.media.MediaFormat
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.TextWatcher
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread
import kotlin.math.abs

class StreamActivity : AppCompatActivity(), SurfaceHolder.Callback {

    companion object {
        private const val VIDEO_PORT = 9998
        private const val INPUT_PORT = 9999
        private const val AUDIO_PORT = 9996

        private const val EVT_MOVE: Byte = 0
        private const val EVT_DOWN: Byte = 1
        private const val EVT_UP: Byte = 2
        private const val EVT_RIGHT_CLICK: Byte = 3
        private const val EVT_SCROLL: Byte = 4
        private const val EVT_KEY: Byte = 5
        private const val EVT_UNICODE: Byte = 6

        private const val VK_BACK = 0x08
        private const val VK_RETURN = 0x0D
    }

    private lateinit var surfaceView: SurfaceView
    private lateinit var tvOverlay: TextView
    private lateinit var tvHud: TextView
    private lateinit var btnEdgeHandle: TextView
    private lateinit var edgeMenu: View
    private lateinit var btnMode: Button
    private lateinit var btnKeyboard: Button
    private lateinit var btnClose: Button
    private lateinit var keyboardBar: View
    private lateinit var btnKeyDone: Button
    private lateinit var etHiddenKey: EditText

    private var host: String = ""
    @Volatile private var running = false
    @Volatile private var surfaceReady = false

    private var videoSocket: Socket? = null
    private var inputSocket: Socket? = null
    private var audioSocket: Socket? = null
    private var audioTrack: AudioTrack? = null
    private var inputOut: OutputStream? = null
    private var codec: MediaCodec? = null

    private val inputQueue = LinkedBlockingQueue<ByteArray>(512)
    private val frameCounter = AtomicInteger(0)

    private var streamW = 1920
    private var streamH = 1080

    // Mode: true = Direct Tablet Touch, false = Trackpad Cursor Mode
    private var touchMode = true
    private var edgeExpanded = false

    private val mainHandler = Handler(Looper.getMainLooper())
    private val autoHideEdgeRunnable = Runnable { collapseEdgeMenu() }
    private val fpsRunnable = object : Runnable {
        override fun run() {
            if (!running) return
            val fps = frameCounter.getAndSet(0)
            val modeLabel = if (touchMode) "TOUCH" else "TRACKPAD"
            tvHud.text = "$fps FPS • $modeLabel"
            mainHandler.postDelayed(this, 1000)
        }
    }

    // Touch gesture state (Tap = Click, 2x Tap = Double-Click, Tap-then-Hold/Drag = Selection Box!)
    private var downX = 0f
    private var downY = 0f
    private var lastTapUpTime = 0L
    private var lastTapX = 0f
    private var lastTapY = 0f
    private var isDragHolding = false
    private var isMoving = false
    private var longPressTriggered = false
    private var twoFingerActive = false
    private var lastScrollY = 0f
    private var lastScrollX = 0f
    private var accScrollY = 0f
    private var accScrollX = 0f
    private var lastScrollSentMs = 0L

    private val longPressRunnable = Runnable {
        if (!twoFingerActive && !isMoving && !isDragHolding) {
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
        tvHud = findViewById(R.id.tvHud)
        btnEdgeHandle = findViewById(R.id.btnEdgeHandle)
        edgeMenu = findViewById(R.id.edgeMenu)
        btnMode = findViewById(R.id.btnMode)
        btnKeyboard = findViewById(R.id.btnKeyboard)
        btnClose = findViewById(R.id.btnClose)
        keyboardBar = findViewById(R.id.keyboardBar)
        btnKeyDone = findViewById(R.id.btnKeyDone)
        etHiddenKey = findViewById(R.id.etHiddenKey)

        btnKeyDone.setOnClickListener { hideSoftKeyboard() }

        btnEdgeHandle.setOnClickListener { v ->
            v.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            if (edgeExpanded) collapseEdgeMenu() else expandEdgeMenu()
        }

        btnMode.setOnClickListener { v ->
            v.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            touchMode = !touchMode
            btnMode.text = if (touchMode) "Touch" else "Trackpad"
            val modeLabel = if (touchMode) "TOUCH" else "TRACKPAD"
            tvHud.text = "-- FPS • $modeLabel"
            resetAutoHide()
        }

        btnKeyboard.setOnClickListener { v ->
            v.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            collapseEdgeMenu()
            openSoftKeyboard()
        }

        btnClose.setOnClickListener { v ->
            v.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            finish()
        }

        setupHiddenKeyboardInput()

        surfaceView.holder.addCallback(this)
        surfaceView.setOnTouchListener { _, ev ->
            handleTouch(ev)
            true
        }
    }

    private var lastTypedText = ""
    private var suppressWatcher = false

    private fun setupHiddenKeyboardInput() {
        etHiddenKey.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                if (suppressWatcher || s == null) return
                val cur = s.toString()
                if (cur.length > lastTypedText.length) {
                    val added = cur.substring(lastTypedText.length)
                    for (ch in added) {
                        sendEvent(EVT_UNICODE, ch.code, 0, 0, 0)
                    }
                } else if (cur.length < lastTypedText.length) {
                    val removed = lastTypedText.length - cur.length
                    for (i in 0 until removed) {
                        sendEvent(EVT_KEY, VK_BACK, 0, 0, 0)
                    }
                }
                lastTypedText = cur
            }
            override fun afterTextChanged(s: Editable?) {}
        })

        etHiddenKey.setOnKeyListener { _, keyCode, event ->
            if (event.action == KeyEvent.ACTION_DOWN && keyCode == KeyEvent.KEYCODE_ENTER) {
                sendEvent(EVT_KEY, VK_RETURN, 0, 0, 0)
                suppressWatcher = true
                etHiddenKey.setText("")
                lastTypedText = ""
                suppressWatcher = false
                return@setOnKeyListener true
            }
            false
        }
    }

    private fun openSoftKeyboard() {
        keyboardBar.visibility = View.VISIBLE
        etHiddenKey.requestFocus()
        val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
        imm.showSoftInput(etHiddenKey, InputMethodManager.SHOW_IMPLICIT)
    }

    private fun hideSoftKeyboard() {
        keyboardBar.visibility = View.GONE
        suppressWatcher = true
        etHiddenKey.setText("")
        lastTypedText = ""
        suppressWatcher = false
        etHiddenKey.clearFocus()
        val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
        imm.hideSoftInputFromWindow(etHiddenKey.windowToken, 0)
    }

    private fun expandEdgeMenu() {
        edgeExpanded = true
        btnEdgeHandle.text = "›"
        btnEdgeHandle.alpha = 0.95f
        edgeMenu.bringToFront()
        btnEdgeHandle.bringToFront()
        edgeMenu.visibility = View.VISIBLE
        edgeMenu.alpha = 0f
        edgeMenu.translationX = 160f
        edgeMenu.animate()
            .alpha(1f)
            .translationX(0f)
            .setDuration(240)
            .setInterpolator(android.view.animation.DecelerateInterpolator())
            .start()
        resetAutoHide()
    }

    private fun resetAutoHide() {
        mainHandler.removeCallbacks(autoHideEdgeRunnable)
        mainHandler.postDelayed(autoHideEdgeRunnable, 4000)
    }

    private fun collapseEdgeMenu() {
        edgeExpanded = false
        mainHandler.removeCallbacks(autoHideEdgeRunnable)
        btnEdgeHandle.text = "‹"
        btnEdgeHandle.alpha = 0.65f
        edgeMenu.animate()
            .alpha(0f)
            .translationX(160f)
            .setDuration(200)
            .setInterpolator(android.view.animation.AccelerateInterpolator())
            .withEndAction { edgeMenu.visibility = View.GONE }
            .start()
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
            mainHandler.postDelayed(fpsRunnable, 1000)
            startInputLoop()
            startAudioLoop()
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
        mainHandler.removeCallbacks(fpsRunnable)
        try { videoSocket?.close() } catch (_: Exception) {}
        try { inputSocket?.close() } catch (_: Exception) {}
        try { audioSocket?.close() } catch (_: Exception) {}
        try { audioTrack?.stop() } catch (_: Exception) {}
        try { audioTrack?.release() } catch (_: Exception) {}
        audioTrack = null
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
                if (keyboardBar.visibility == View.VISIBLE) {
                    hideSoftKeyboard()
                }
                twoFingerActive = false
                longPressTriggered = false
                isMoving = false
                isDragHolding = false
                downX = ev.x
                downY = ev.y
                lastScrollY = ev.y
                lastScrollX = ev.x
                accScrollY = 0f
                accScrollX = 0f

                val now = System.currentTimeMillis()
                val nearLast = abs(ev.x - lastTapX) < 42f && abs(ev.y - lastTapY) < 42f
                if (now - lastTapUpTime < 340L && nearLast) {
                    // Double-tap-and-drag! Hold left mouse button down for Windows selection box / drag
                    isDragHolding = true
                    val (nx, ny) = mapToNorm(lastTapX, lastTapY)
                    sendEvent(EVT_DOWN, nx, ny, 0, 0)
                } else {
                    if (!touchMode) {
                        val (nx, ny) = mapToNorm(ev.x, ev.y)
                        sendEvent(EVT_MOVE, nx, ny, 0, 0)
                    }
                    mainHandler.postDelayed(longPressRunnable, 480)
                }
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                mainHandler.removeCallbacks(longPressRunnable)
                if (isDragHolding) {
                    val (nx, ny) = mapToNorm(ev.x, ev.y)
                    sendEvent(EVT_UP, nx, ny, 0, 0)
                    isDragHolding = false
                }
                if (ev.pointerCount == 2) {
                    twoFingerActive = true
                    lastScrollY = (ev.getY(0) + ev.getY(1)) / 2f
                    lastScrollX = (ev.getX(0) + ev.getX(1)) / 2f
                }
            }
            MotionEvent.ACTION_MOVE -> {
                if (longPressTriggered) return
                if (isDragHolding) {
                    // Actively dragging with left button held down (blue selection box, window drag, text select!)
                    val (nx, ny) = mapToNorm(ev.x, ev.y)
                    sendEvent(EVT_MOVE, nx, ny, 0, 0)
                    return
                }
                val curY = if (twoFingerActive && ev.pointerCount >= 2) (ev.getY(0) + ev.getY(1)) / 2f else ev.y
                val curX = if (twoFingerActive && ev.pointerCount >= 2) (ev.getX(0) + ev.getX(1)) / 2f else ev.x
                val dyTotal = abs(curY - downY)
                val dxTotal = abs(curX - downX)

                if (!isMoving && (dyTotal > 16f || dxTotal > 16f)) {
                    mainHandler.removeCallbacks(longPressRunnable)
                    isMoving = true
                    if (touchMode || twoFingerActive) {
                        val (nx, ny) = mapToNorm(downX, downY)
                        sendEvent(EVT_MOVE, nx, ny, 0, 0)
                    }
                }

                if (isMoving) {
                    if (touchMode || twoFingerActive) {
                        // Smooth throttled scrolling (16ms batching -> zero lag)
                        accScrollY += (curY - lastScrollY)
                        accScrollX += (lastScrollX - curX)
                        lastScrollY = curY
                        lastScrollX = curX

                        val now = System.currentTimeMillis()
                        if (now - lastScrollSentMs >= 16 && (abs(accScrollY) >= 4f || abs(accScrollX) >= 4f)) {
                            val wheelY = (accScrollY * 2.4f).toInt().coerceIn(-360, 360)
                            val wheelX = (accScrollX * 2.4f).toInt().coerceIn(-360, 360)
                            sendEvent(EVT_SCROLL, 0, 0, wheelX, wheelY)
                            accScrollY = 0f
                            accScrollX = 0f
                            lastScrollSentMs = now
                        }
                    } else {
                        // Trackpad mode: move cursor freely without clicking
                        val (nx, ny) = mapToNorm(ev.x, ev.y)
                        sendEvent(EVT_MOVE, nx, ny, 0, 0)
                    }
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                mainHandler.removeCallbacks(longPressRunnable)
                if (isDragHolding) {
                    // Release left button cleanly (finishes selection box OR completes 2nd click of double-click!)
                    val (nx, ny) = mapToNorm(ev.x, ev.y)
                    sendEvent(EVT_UP, nx, ny, 0, 0)
                    isDragHolding = false
                    lastTapUpTime = 0L
                } else if (!longPressTriggered && !isMoving) {
                    val (nx, ny) = mapToNorm(ev.x, ev.y)
                    if (twoFingerActive) {
                        sendEvent(EVT_RIGHT_CLICK, nx, ny, 0, 0)
                        lastTapUpTime = 0L
                    } else {
                        sendEvent(EVT_DOWN, nx, ny, 0, 0)
                        sendEvent(EVT_UP, nx, ny, 0, 0)
                        lastTapUpTime = System.currentTimeMillis()
                        lastTapX = ev.x
                        lastTapY = ev.y
                    }
                } else {
                    lastTapUpTime = 0L
                }
                isMoving = false
                twoFingerActive = false
                accScrollY = 0f
                accScrollX = 0f
            }
        }
    }

    private fun startAudioLoop() {
        thread(name = "MirrorTouch-Audio") {
            while (running) {
                try {
                    val sock = Socket()
                    sock.tcpNoDelay = true
                    sock.connect(InetSocketAddress(host, AUDIO_PORT), 4000)
                    audioSocket = sock

                    val dis = DataInputStream(BufferedInputStream(sock.getInputStream(), 16384))
                    val sampleRate = dis.readInt()
                    val channels = dis.readInt()
                    val channelMask = if (channels == 1) AudioFormat.CHANNEL_OUT_MONO else AudioFormat.CHANNEL_OUT_STEREO

                    val minBuf = AudioTrack.getMinBufferSize(sampleRate, channelMask, AudioFormat.ENCODING_PCM_16BIT)
                    val track = AudioTrack.Builder()
                        .setAudioAttributes(
                            AudioAttributes.Builder()
                                .setUsage(AudioAttributes.USAGE_MEDIA)
                                .setContentType(AudioAttributes.CONTENT_TYPE_MOVIE)
                                .build()
                        )
                        .setAudioFormat(
                            AudioFormat.Builder()
                                .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                                .setSampleRate(sampleRate)
                                .setChannelMask(channelMask)
                                .build()
                        )
                        .setBufferSizeInBytes(minBuf.coerceAtLeast(4096))
                        .setTransferMode(AudioTrack.MODE_STREAM)
                        .apply {
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                                setPerformanceMode(AudioTrack.PERFORMANCE_MODE_LOW_LATENCY)
                            }
                        }
                        .build()

                    audioTrack = track
                    track.play()

                    val buf = ByteArray(4096)
                    while (running) {
                        val n = dis.read(buf)
                        if (n <= 0) break
                        track.write(buf, 0, n)
                    }
                } catch (_: Exception) {
                    try { audioSocket?.close() } catch (_: Exception) {}
                    try { audioTrack?.stop() } catch (_: Exception) {}
                    try { audioTrack?.release() } catch (_: Exception) {}
                    audioTrack = null
                    if (running) Thread.sleep(1500)
                }
            }
        }
    }

    private fun startInputLoop() {
        thread(name = "MirrorTouch-Input") {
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
        thread(name = "MirrorTouch-Video") {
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

                setStatus("Starting GPU decoder (${streamW}x${streamH}@${fps})...")

                val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, streamW, streamH)
                format.setInteger(MediaFormat.KEY_FRAME_RATE, fps)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    format.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
                }
                format.setInteger(MediaFormat.KEY_PRIORITY, 0)

                val decoder = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
                decoder.configure(format, holder.surface, null, 0)
                decoder.start()
                codec = decoder

                setStatus("", false)

                val drainThread = thread(name = "MirrorTouch-Drain") {
                    val info = MediaCodec.BufferInfo()
                    while (running) {
                        try {
                            val outIdx = decoder.dequeueOutputBuffer(info, 10000)
                            if (outIdx >= 0) {
                                decoder.releaseOutputBuffer(outIdx, true)
                                frameCounter.incrementAndGet()
                            }
                        } catch (_: Exception) {
                            break
                        }
                    }
                }

                val readBuf = ByteArray(65536)
                var acc = ByteArray(0)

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
                            feedDecoder(decoder, merged.copyOfRange(s, e))
                        }
                        acc = merged.copyOfRange(startPositions.last(), merged.size)
                    } else {
                        acc = merged
                        if (acc.size > 2 * 1024 * 1024) {
                            feedDecoder(decoder, acc)
                            acc = ByteArray(0)
                        }
                    }
                }

                drainThread.interrupt()
            } catch (e: Exception) {
                if (running) {
                    setStatus("Connection error: ${e.message}\nTap ‹ on right edge to disconnect.")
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
            var inIdx = -1
            var tries = 0
            while (running && inIdx < 0 && tries < 4) {
                inIdx = decoder.dequeueInputBuffer(10000)
                tries++
            }
            if (inIdx < 0 || !running) return
            val buf = decoder.getInputBuffer(inIdx) ?: return
            buf.clear()
            if (nal.size <= buf.remaining()) {
                buf.put(nal)
                decoder.queueInputBuffer(inIdx, 0, nal.size, System.nanoTime() / 1000L, 0)
            } else {
                decoder.queueInputBuffer(inIdx, 0, 0, System.nanoTime() / 1000L, 0)
            }
        } catch (_: Exception) {
        }
    }
}
