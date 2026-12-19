package com.touchlink.app

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaCodec
import android.media.MediaFormat
import android.media.MediaRecorder
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.TextWatcher
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.LayoutInflater
import android.view.MotionEvent
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.PopupWindow
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.DataOutputStream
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
        private const val MIC_PORT = 9995

        private const val EVT_MOVE: Byte = 0
        private const val EVT_DOWN: Byte = 1
        private const val EVT_UP: Byte = 2
        private const val EVT_RIGHT_CLICK: Byte = 3
        private const val EVT_SCROLL: Byte = 4
        private const val EVT_KEY: Byte = 5
        private const val EVT_UNICODE: Byte = 6
        private const val EVT_KEY_DOWN: Byte = 7
        private const val EVT_KEY_UP: Byte = 8
        private const val EVT_REL_MOVE: Byte = 9
        private const val EVT_KEY_COMBO: Byte = 10
        private const val EVT_DOWN_HERE: Byte = 11
        private const val EVT_UP_HERE: Byte = 12
        private const val EVT_RIGHT_CLICK_HERE: Byte = 13
        private const val REQ_MIC_PERMISSION = 201

        // Windows Virtual Key codes
        private const val VK_BACK = 0x08
        private const val VK_TAB = 0x09
        private const val VK_RETURN = 0x0D
        private const val VK_SHIFT = 0x10
        private const val VK_CONTROL = 0x11
        private const val VK_MENU = 0x12 // Alt
        private const val VK_ESCAPE = 0x1B
        private const val VK_SPACE = 0x20
        private const val VK_LEFT = 0x25
        private const val VK_UP = 0x26
        private const val VK_RIGHT = 0x27
        private const val VK_DOWN = 0x28
        private const val VK_LWIN = 0x5B
        private const val VK_W = 0x57
        private const val VK_A = 0x41
        private const val VK_S = 0x53
        private const val VK_D = 0x44
        private const val VK_Q = 0x51
        private const val VK_E = 0x45
        private const val VK_R = 0x52
        private const val VK_F = 0x46
        private const val VK_C = 0x43
        private const val VK_V = 0x56
        private const val VK_Z = 0x5A
    }

    private lateinit var surfaceView: SurfaceView
    private lateinit var tvOverlay: TextView
    private lateinit var tvHud: TextView
    private lateinit var btnEdgeHandle: TextView
    private lateinit var edgeMenu: View
    private lateinit var edgePopup: PopupWindow
    private lateinit var btnGameMode: Button
    private lateinit var btnKeyboard: Button
    private lateinit var btnClose: Button
    private lateinit var gameOverlay: View
    private lateinit var keyboardBar: View
    private lateinit var btnKeyDone: Button
    private lateinit var etHiddenKey: EditText

    private var host: String = ""
    @Volatile private var running = false
    @Volatile private var surfaceReady = false
    private var currentHolder: SurfaceHolder? = null

    private var videoSocket: Socket? = null
    private var inputSocket: Socket? = null
    private var audioSocket: Socket? = null
    private var micSocket: Socket? = null
    private var audioTrack: AudioTrack? = null
    private var audioRecord: AudioRecord? = null
    private var inputOut: OutputStream? = null
    private var codec: MediaCodec? = null

    private val inputQueue = LinkedBlockingQueue<ByteArray>(512)
    private val frameCounter = AtomicInteger(0)

    private var streamW = 1920
    private var streamH = 1080

    // Unified Touch mode with full multi-touch gestures & double-tap drag selection box
    private var gameMode = false
    @Volatile private var micEnabled = true
    private var edgeExpanded = false

    private val mainHandler = Handler(Looper.getMainLooper())
    private val autoHideEdgeRunnable = Runnable { collapseEdgeMenu() }
    private val fpsRunnable = object : Runnable {
        override fun run() {
            if (!running) return
            val fps = frameCounter.getAndSet(0)
            tvHud.text = "$fps FPS • TOUCH"
            mainHandler.postDelayed(this, 1000)
        }
    }

    // Touch gesture state
    private var downX = 0f
    private var downY = 0f
    private var lastMoveX = 0f
    private var lastMoveY = 0f
    private var relAccX = 0f
    private var relAccY = 0f
    private var lastLookX = 0f
    private var lastLookY = 0f
    private var lastTapUpTime = 0L
    private var lastTapX = 0f
    private var lastTapY = 0f
    private var isDragHolding = false
    private var isMoving = false
    private var longPressTriggered = false
    private var twoFingerActive = false
    private var threeFingerActive = false
    private var maxPointerCount = 0
    private var threeFingerStartX = 0f
    private var threeFingerStartY = 0f
    private var threeFingerHandled = false
    private var lastPinchDist = 0f
    private var lastScrollY = 0f
    private var lastScrollX = 0f
    private var accScrollY = 0f
    private var accScrollX = 0f
    private var lastScrollSentMs = 0L

    private val longPressRunnable = Runnable {
        if (!gameMode && !twoFingerActive && !threeFingerActive && !isMoving && !isDragHolding) {
            longPressTriggered = false
            isDragHolding = true
            surfaceView.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
            val (nx, ny) = mapToNorm(downX, downY)
            sendEvent(EVT_DOWN, nx, ny, 0, 0)
        }
    }

    // Holding completely still in one spot for ~2 seconds fires Right Click
    private val rightClickHoldRunnable = Runnable {
        if (!gameMode && !twoFingerActive && !threeFingerActive && !isMoving) {
            if (isDragHolding) {
                val (nx, ny) = mapToNorm(downX, downY)
                sendEvent(EVT_UP, nx, ny, 0, 0)
                isDragHolding = false
            }
            longPressTriggered = true
            surfaceView.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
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
        btnEdgeHandle = findViewById(R.id.btnEdgeHandle)

        // Inflate side panel into a TRUE floating PopupWindow overlay so it NEVER clips behind SurfaceView
        edgeMenu = LayoutInflater.from(this).inflate(R.layout.popup_edge_menu, null)
        edgePopup = PopupWindow(
            edgeMenu,
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
            false
        ).apply {
            isOutsideTouchable = true
            isClippingEnabled = false
            elevation = 40f
            setOnDismissListener {
                edgeExpanded = false
                btnEdgeHandle.text = "‹"
                btnEdgeHandle.alpha = 0.82f
                mainHandler.removeCallbacks(autoHideEdgeRunnable)
            }
        }

        tvHud = edgeMenu.findViewById(R.id.tvHud)
        btnGameMode = edgeMenu.findViewById(R.id.btnGameMode)
        btnKeyboard = edgeMenu.findViewById(R.id.btnKeyboard)
        btnClose = edgeMenu.findViewById(R.id.btnClose)

        gameOverlay = findViewById(R.id.gameOverlay)
        keyboardBar = findViewById(R.id.keyboardBar)
        btnKeyDone = findViewById(R.id.btnKeyDone)
        etHiddenKey = findViewById(R.id.etHiddenKey)

        surfaceView.setZOrderMediaOverlay(false)
        btnEdgeHandle.bringToFront()

        // Lift keyboardBar cleanly RIGHT above Samsung soft keyboard in fullscreen mode!
        val rootView = findViewById<View>(R.id.streamRoot)
        ViewCompat.setOnApplyWindowInsetsListener(rootView) { _, insets ->
            val imeHeight = insets.getInsets(WindowInsetsCompat.Type.ime()).bottom
            keyboardBar.translationY = -imeHeight.toFloat()
            if (imeHeight > 0 && keyboardBar.visibility == View.VISIBLE) {
                keyboardBar.bringToFront()
            }
            insets
        }

        btnKeyDone.setOnClickListener { hideSoftKeyboard() }

        // Keyboard shortcut strip buttons (Ctrl+C/V/A/Z, Tab, Esc)
        bindQuickCombo(R.id.btnKbCtrlC, VK_CONTROL, VK_C)
        bindQuickCombo(R.id.btnKbCtrlV, VK_CONTROL, VK_V)
        bindQuickCombo(R.id.btnKbCtrlA, VK_CONTROL, VK_A)
        bindQuickCombo(R.id.btnKbCtrlZ, VK_CONTROL, VK_Z)
        bindQuickKey(R.id.btnKbTab, VK_TAB)
        bindQuickKey(R.id.btnKbEsc, VK_ESCAPE)
        bindQuickKey(R.id.btnKbWin, VK_LWIN)
        bindQuickKey(R.id.btnKbCtrl, VK_CONTROL)
        bindQuickKey(R.id.btnKbAlt, VK_MENU)
        bindQuickKey(R.id.btnKbF1, 0x70)
        bindQuickKey(R.id.btnKbF2, 0x71)
        bindQuickKey(R.id.btnKbF3, 0x72)
        bindQuickKey(R.id.btnKbF4, 0x73)
        bindQuickKey(R.id.btnKbF5, 0x74)
        bindQuickKey(R.id.btnKbF6, 0x75)
        bindQuickKey(R.id.btnKbF7, 0x76)
        bindQuickKey(R.id.btnKbF8, 0x77)
        bindQuickKey(R.id.btnKbF9, 0x78)
        bindQuickKey(R.id.btnKbF10, 0x79)
        bindQuickKey(R.id.btnKbF11, 0x7A)
        bindQuickKey(R.id.btnKbF12, 0x7B)
        bindQuickKey(R.id.btnKbEnter, VK_RETURN)
        bindQuickKey(R.id.btnKbLeft, VK_LEFT)
        bindQuickKey(R.id.btnKbUp, VK_UP)
        bindQuickKey(R.id.btnKbDown, VK_DOWN)
        bindQuickKey(R.id.btnKbRight, VK_RIGHT)

        btnEdgeHandle.setOnClickListener { v ->
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            if (edgeExpanded) collapseEdgeMenu() else expandEdgeMenu()
        }

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC_PERMISSION)
        }

        btnGameMode.setOnClickListener { v ->
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            gameMode = !gameMode
            btnGameMode.text = if (gameMode) "Game Pad: ON" else "Game Pad: OFF"
            gameOverlay.visibility = if (gameMode) View.VISIBLE else View.GONE
            if (gameMode) {
                gameOverlay.bringToFront()
                btnEdgeHandle.bringToFront()
            }
            resetAutoHide()
        }

        btnKeyboard.setOnClickListener { v ->
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            collapseEdgeMenu()
            openSoftKeyboard()
        }

        edgeMenu.findViewById<Button>(R.id.btnGuide).setOnClickListener { v ->
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            collapseEdgeMenu()
            showUserGuideDialog()
        }

        btnClose.setOnClickListener { v ->
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            finish()
        }

        edgeMenu.findViewById<Button>(R.id.btnWin).setOnClickListener { v ->
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            sendEvent(EVT_KEY, VK_LWIN, 0, 0, 0)
            resetAutoHide()
        }

        // Only Esc added to the original compact side panel
        edgeMenu.findViewById<Button>(R.id.btnEsc).setOnClickListener { v ->
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            sendEvent(EVT_KEY, VK_ESCAPE, 0, 0, 0)
            resetAutoHide()
        }

        // Game console hold/release buttons (Minecraft / FPS ready!)
        bindHoldKey(R.id.btnKeyW, VK_W)
        bindHoldKey(R.id.btnKeyA, VK_A)
        bindHoldKey(R.id.btnKeyS, VK_S)
        bindHoldKey(R.id.btnKeyD, VK_D)
        bindHoldKey(R.id.btnGameQ, VK_Q)
        bindHoldKey(R.id.btnGameE, VK_E)
        bindHoldKey(R.id.btnGameR, VK_R)
        bindHoldKey(R.id.btnGameF, VK_F)
        bindHoldKey(R.id.btnGameJump, VK_SPACE)
        bindHoldKey(R.id.btnGameShift, VK_SHIFT)
        bindHoldMouse(R.id.btnGameLmb, isRight = false)
        bindHoldMouse(R.id.btnGameRmb, isRight = true)

        setupHiddenKeyboardInput()

        surfaceView.holder.addCallback(this)
        surfaceView.setOnTouchListener { _, ev ->
            handleTouch(ev)
            true
        }
    }

    private fun bindQuickKey(id: Int, vk: Int) {
        findViewById<Button>(id).setOnClickListener { v ->
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            sendEvent(EVT_KEY, vk, 0, 0, 0)
            resetAutoHide()
        }
    }

    private fun bindQuickCombo(id: Int, modVk: Int, keyVk: Int) {
        findViewById<Button>(id).setOnClickListener { v ->
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            sendEvent(EVT_KEY_COMBO, modVk, keyVk, 0, 0)
            resetAutoHide()
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun bindHoldKey(id: Int, vk: Int) {
        findViewById<Button>(id).setOnTouchListener { v, ev ->
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                    v.alpha = 1f
                    sendEvent(EVT_KEY_DOWN, vk, 0, 0, 0)
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    v.alpha = 0.72f
                    sendEvent(EVT_KEY_UP, vk, 0, 0, 0)
                }
            }
            true
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun bindHoldMouse(id: Int, isRight: Boolean) {
        findViewById<Button>(id).setOnTouchListener { v, ev ->
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                    v.alpha = 1f
                    if (isRight) {
                        sendEvent(EVT_RIGHT_CLICK, 32767, 32767, 0, 0)
                    } else {
                        sendEvent(EVT_DOWN, 32767, 32767, 0, 0)
                    }
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    v.alpha = 0.75f
                    if (!isRight) sendEvent(EVT_UP, 32767, 32767, 0, 0)
                }
            }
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
                    for (ch in added) sendEvent(EVT_UNICODE, ch.code, 0, 0, 0)
                } else if (cur.length < lastTypedText.length) {
                    val removed = lastTypedText.length - cur.length
                    for (i in 0 until removed) sendEvent(EVT_KEY, VK_BACK, 0, 0, 0)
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
        keyboardBar.bringToFront()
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

    private fun showUserGuideDialog() {
        val guideText = """
TOUCH & MOUSE
• 1-finger tap  →  Left Click
• 1-finger hold (~0.4s) + slide  →  Drag / Blue Selection Box
• Double-tap hold + slide  →  Drag / Selection Box
• 1-finger hold still (~2s)  →  Right Click
• 2-finger tap  →  Right Click

SCROLL & ZOOM
• 1-finger or 2-finger slide  →  Scroll (up/down/left/right)
• 2-finger pinch in / out  →  Zoom (Ctrl + Scroll)

MULTI-TOUCH WINDOWS GESTURES
• 3-finger swipe UP or tap  →  Task View (Win + Tab)
• 3-finger swipe DOWN  →  Show Desktop (Win + D)
• 3-finger swipe LEFT / RIGHT  →  Switch Apps (Alt + Tab)

SIDE PANEL & KEYBOARD BAR
• ⊞ Win, Esc, ↵ Enter, Ctrl, Alt, Tab, F1–F12
• Arrow Keys: ←  ↑  ↓  →
• Quick Combos: Ctrl+C, Ctrl+V, Ctrl+A, Ctrl+Z
• Game Pad: WASD + Q/E/R/F + ATK/USE + SHFT/JMP

AUDIO & MIC
• Automatically routes PC Audio & Tablet Mic while connected.
• Server restores laptop Speaker & Mic on disconnect.
        """.trimIndent()

        AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
            .setTitle("MirrorTouch — Quick Guide")
            .setMessage(guideText)
            .setPositiveButton("Got it", null)
            .show()
    }

    private fun expandEdgeMenu() {
        edgeExpanded = true
        btnEdgeHandle.text = "›"
        btnEdgeHandle.alpha = 0.95f
        val root = findViewById<View>(R.id.streamRoot)
        val marginPx = (38 * resources.displayMetrics.density).toInt()
        if (!edgePopup.isShowing) {
            edgePopup.showAtLocation(root, Gravity.END or Gravity.CENTER_VERTICAL, marginPx, 0)
        }
        resetAutoHide()
    }

    private fun resetAutoHide() {
        mainHandler.removeCallbacks(autoHideEdgeRunnable)
        mainHandler.postDelayed(autoHideEdgeRunnable, 5500)
    }

    private fun collapseEdgeMenu() {
        edgeExpanded = false
        mainHandler.removeCallbacks(autoHideEdgeRunnable)
        btnEdgeHandle.text = "‹"
        btnEdgeHandle.alpha = 0.82f
        if (edgePopup.isShowing) {
            edgePopup.dismiss()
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
        currentHolder = holder
        if (!running) {
            running = true
            mainHandler.postDelayed(fpsRunnable, 1000)
            startInputLoop()
            startAudioLoop()
            startMicLoop()
            startVideoLoop()
        }
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
        currentHolder = holder
    }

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
        mainHandler.removeCallbacks(rightClickHoldRunnable)
        mainHandler.removeCallbacks(autoHideEdgeRunnable)
        mainHandler.removeCallbacks(fpsRunnable)
        try { if (edgePopup.isShowing) edgePopup.dismiss() } catch (_: Exception) {}
        try { videoSocket?.close() } catch (_: Exception) {}
        try { inputSocket?.close() } catch (_: Exception) {}
        try { audioSocket?.close() } catch (_: Exception) {}
        try { micSocket?.close() } catch (_: Exception) {}
        try { audioTrack?.stop(); audioTrack?.release() } catch (_: Exception) {}
        try { audioRecord?.stop(); audioRecord?.release() } catch (_: Exception) {}
        audioTrack = null
        audioRecord = null
        try { codec?.stop(); codec?.release() } catch (_: Exception) {}
        codec = null
    }

    private fun setStatus(msg: String, visible: Boolean = true) {
        runOnUiThread {
            tvOverlay.text = msg
            tvOverlay.visibility = if (visible) View.VISIBLE else View.GONE
            if (visible) {
                tvOverlay.bringToFront()
                btnEdgeHandle.bringToFront()
            }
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
        if (gameMode) {
            // Minecraft / 3D FPS camera look via relative mouse deltas
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    lastLookX = ev.x
                    lastLookY = ev.y
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = ((ev.x - lastLookX) * 1.8f).toInt()
                    val dy = ((ev.y - lastLookY) * 1.8f).toInt()
                    if (dx != 0 || dy != 0) {
                        sendEvent(EVT_REL_MOVE, 0, 0, dx.coerceIn(-400, 400), dy.coerceIn(-400, 400))
                        lastLookX = ev.x
                        lastLookY = ev.y
                    }
                }
            }
            return
        }

        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                if (keyboardBar.visibility == View.VISIBLE) hideSoftKeyboard()
                twoFingerActive = false
                threeFingerActive = false
                threeFingerHandled = false
                maxPointerCount = 1
                lastPinchDist = 0f
                longPressTriggered = false
                isMoving = false
                isDragHolding = false
                downX = ev.x
                downY = ev.y
                lastMoveX = ev.x
                lastMoveY = ev.y
                relAccX = 0f
                relAccY = 0f
                lastScrollY = ev.y
                lastScrollX = ev.x
                accScrollY = 0f
                accScrollX = 0f

                val now = System.currentTimeMillis()
                val nearLast = abs(ev.x - lastTapX) < 90f && abs(ev.y - lastTapY) < 90f
                if (now - lastTapUpTime < 400L && nearLast) {
                    isDragHolding = true
                    val (nx, ny) = mapToNorm(lastTapX, lastTapY)
                    sendEvent(EVT_DOWN, nx, ny, 0, 0)
                } else {
                    mainHandler.postDelayed(longPressRunnable, 380)
                    mainHandler.postDelayed(rightClickHoldRunnable, 2000)
                }
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                mainHandler.removeCallbacks(longPressRunnable)
        mainHandler.removeCallbacks(rightClickHoldRunnable)
                if (isDragHolding) {
                    val (nx, ny) = mapToNorm(ev.x, ev.y)
                    sendEvent(EVT_UP, nx, ny, 0, 0)
                    isDragHolding = false
                }
                if (ev.pointerCount > maxPointerCount) maxPointerCount = ev.pointerCount
                if (ev.pointerCount == 2 && !threeFingerActive) {
                    twoFingerActive = true
                    lastScrollY = (ev.getY(0) + ev.getY(1)) / 2f
                    lastScrollX = (ev.getX(0) + ev.getX(1)) / 2f
                    val pdx = ev.getX(0) - ev.getX(1)
                    val pdy = ev.getY(0) - ev.getY(1)
                    lastPinchDist = kotlin.math.sqrt(pdx * pdx + pdy * pdy)
                } else if (ev.pointerCount >= 3) {
                    twoFingerActive = false
                    threeFingerActive = true
                    threeFingerHandled = false
                    threeFingerStartX = (ev.getX(0) + ev.getX(1) + ev.getX(2)) / 3f
                    threeFingerStartY = (ev.getY(0) + ev.getY(1) + ev.getY(2)) / 3f
                }
            }
            MotionEvent.ACTION_MOVE -> {
                if (longPressTriggered) return
                if (isDragHolding) {
                    if (abs(ev.x - downX) > 26f || abs(ev.y - downY) > 26f) {
                        isMoving = true
                        mainHandler.removeCallbacks(rightClickHoldRunnable)
                    }
                    val (nx, ny) = mapToNorm(ev.x, ev.y)
                    sendEvent(EVT_MOVE, nx, ny, 0, 0)
                    return
                }
                if (threeFingerActive && ev.pointerCount >= 3) {
                    if (!threeFingerHandled) {
                        val avgX = (ev.getX(0) + ev.getX(1) + ev.getX(2)) / 3f
                        val avgY = (ev.getY(0) + ev.getY(1) + ev.getY(2)) / 3f
                        val dx3 = avgX - threeFingerStartX
                        val dy3 = avgY - threeFingerStartY
                        val threshold = 70f
                        if (abs(dy3) > threshold && abs(dy3) > abs(dx3)) {
                            threeFingerHandled = true
                            if (dy3 < 0) {
                                // 3-finger swipe UP -> Windows Task View (Win+Tab)
                                sendEvent(EVT_KEY_COMBO, VK_LWIN, VK_TAB, 0, 0)
                            } else {
                                // 3-finger swipe DOWN -> Show Desktop (Win+D)
                                sendEvent(EVT_KEY_COMBO, VK_LWIN, VK_D, 0, 0)
                            }
                        } else if (abs(dx3) > threshold && abs(dx3) > abs(dy3)) {
                            threeFingerHandled = true
                            // 3-finger swipe LEFT/RIGHT -> Switch Apps (Alt+Tab)
                            sendEvent(EVT_KEY_COMBO, VK_MENU, VK_TAB, 0, 0)
                        }
                    }
                    return
                }
                if (maxPointerCount >= 2 && ev.pointerCount == 1) {
                    // Ignore trailing single finger lift after a multi-touch gesture
                    return
                }
                val curY = if (twoFingerActive && ev.pointerCount >= 2) (ev.getY(0) + ev.getY(1)) / 2f else ev.y
                val curX = if (twoFingerActive && ev.pointerCount >= 2) (ev.getX(0) + ev.getX(1)) / 2f else ev.x
                val dyTotal = abs(curY - downY)
                val dxTotal = abs(curX - downX)

                val moveSlop = 28f
                if (!isMoving && (dyTotal > moveSlop || dxTotal > moveSlop)) {
                    mainHandler.removeCallbacks(longPressRunnable)
        mainHandler.removeCallbacks(rightClickHoldRunnable)
                    isMoving = true
                    if (!twoFingerActive) {
                        val (nx, ny) = mapToNorm(downX, downY)
                        sendEvent(EVT_MOVE, nx, ny, 0, 0)
                    }
                }

                if (isMoving) {
                    if (twoFingerActive && ev.pointerCount >= 2) {
                        val pdx = ev.getX(0) - ev.getX(1)
                        val pdy = ev.getY(0) - ev.getY(1)
                        val pinchDist = kotlin.math.sqrt(pdx * pdx + pdy * pdy)
                        val pinchDelta = pinchDist - lastPinchDist
                        if (lastPinchDist > 0f && abs(pinchDelta) > 28f) {
                            // 2-finger pinch zoom (Ctrl + Wheel)
                            val zoomDir = if (pinchDelta > 0f) 120 else -120
                            sendEvent(EVT_KEY_DOWN, VK_CONTROL, 0, 0, 0)
                            sendEvent(EVT_SCROLL, 0, 0, 0, zoomDir)
                            sendEvent(EVT_KEY_UP, VK_CONTROL, 0, 0, 0)
                            lastPinchDist = pinchDist
                            return
                        }
                    }
                    // Unified Touch scroll (1-finger or 2-finger swipe)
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
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                mainHandler.removeCallbacks(longPressRunnable)
        mainHandler.removeCallbacks(rightClickHoldRunnable)
                if (isDragHolding) {
                    val (nx, ny) = mapToNorm(ev.x, ev.y)
                    sendEvent(EVT_UP, nx, ny, 0, 0)
                    isDragHolding = false
                    lastTapUpTime = 0L
                } else if (!longPressTriggered && !isMoving) {
                    if (maxPointerCount >= 3) {
                        if (!threeFingerHandled) {
                            sendEvent(EVT_KEY_COMBO, VK_LWIN, VK_TAB, 0, 0)
                        }
                        lastTapUpTime = 0L
                    } else if (maxPointerCount == 2) {
                        val (nx, ny) = mapToNorm(downX, downY)
                        sendEvent(EVT_RIGHT_CLICK, nx, ny, 0, 0)
                        lastTapUpTime = 0L
                    } else {
                        // Combo & Touch: instant click RIGHT where you tapped!
                        val (nx, ny) = mapToNorm(downX, downY)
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
                threeFingerActive = false
                threeFingerHandled = false
                maxPointerCount = 0
                lastPinchDist = 0f
                accScrollY = 0f
                accScrollX = 0f
                relAccX = 0f
                relAccY = 0f
            }
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_MIC_PERMISSION && grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            micEnabled = true
        }
    }

    private fun startMicLoop() {
        thread(name = "MirrorTouch-Mic") {
            while (running) {
                // Only record/stream mic when explicitly toggled ON (prevents echo/feedback screech!)
                if (!micEnabled) {
                    Thread.sleep(300)
                    continue
                }
                if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                    Thread.sleep(1000)
                    continue
                }
                try {
                    val sampleRate = 48000
                    val channels = 1
                    val minBuf = AudioRecord.getMinBufferSize(
                        sampleRate,
                        AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT
                    ).coerceAtLeast(2048)

                    val rec = AudioRecord(
                        MediaRecorder.AudioSource.MIC,
                        sampleRate,
                        AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT,
                        minBuf
                    )
                    if (rec.state != AudioRecord.STATE_INITIALIZED) {
                        rec.release()
                        Thread.sleep(2000)
                        continue
                    }

                    val sock = Socket()
                    sock.tcpNoDelay = true
                    sock.keepAlive = true
                    sock.connect(InetSocketAddress(host, MIC_PORT), 4000)
                    micSocket = sock
                    audioRecord = rec

                    val dos = DataOutputStream(sock.getOutputStream())
                    dos.writeInt(sampleRate)
                    dos.writeInt(channels)
                    dos.flush()

                    rec.startRecording()
                    val buf = ByteArray(1024)
                    while (running && micEnabled) {
                        val read = rec.read(buf, 0, buf.size)
                        if (read > 0) {
                            dos.write(buf, 0, read)
                        }
                    }
                } catch (_: Exception) {
                    try { micSocket?.close() } catch (_: Exception) {}
                    try { audioRecord?.stop(); audioRecord?.release() } catch (_: Exception) {}
                    audioRecord = null
                    if (running) Thread.sleep(1500)
                }
            }
        }
    }

    private fun startAudioLoop() {
        thread(name = "MirrorTouch-Audio") {
            while (running) {
                try {
                    val sock = Socket()
                    sock.tcpNoDelay = true
                    sock.keepAlive = true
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
                    try { audioTrack?.stop(); audioTrack?.release() } catch (_: Exception) {}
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
                    sock.keepAlive = true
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

    private fun startVideoLoop() {
        thread(name = "MirrorTouch-Video") {
            var attempt = 0
            while (running && surfaceReady) {
                val holder = currentHolder ?: break
                var drainThread: Thread? = null
                try {
                    if (attempt == 0) {
                        setStatus("Connecting to $host:$VIDEO_PORT...")
                    } else {
                        setStatus("Reconnecting to $host... (#$attempt)")
                    }
                    attempt++

                    val sock = Socket()
                    sock.tcpNoDelay = true
                    sock.keepAlive = true
                    // No read timeout — slow down gracefully over distance without disconnecting!
                    sock.soTimeout = 0
                    sock.receiveBufferSize = 512 * 1024
                    sock.connect(InetSocketAddress(host, VIDEO_PORT), 6000)
                    videoSocket = sock

                    val dis = DataInputStream(BufferedInputStream(sock.getInputStream(), 65536))
                    streamW = dis.readInt()
                    streamH = dis.readInt()
                    val fps = dis.readInt()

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

                    attempt = 0
                    setStatus("", false)

                    drainThread = thread(name = "MirrorTouch-Drain") {
                        val info = MediaCodec.BufferInfo()
                        while (running && codec === decoder) {
                            try {
                                val outIdx = decoder.dequeueOutputBuffer(info, 10000)
                                if (outIdx >= 0) {
                                    // Drop stale queued frames if another is already ready -> zero idle latency buildup!
                                    val nextIdx = decoder.dequeueOutputBuffer(info, 0)
                                    if (nextIdx >= 0) {
                                        decoder.releaseOutputBuffer(outIdx, false)
                                        decoder.releaseOutputBuffer(nextIdx, true)
                                        frameCounter.incrementAndGet()
                                    } else {
                                        decoder.releaseOutputBuffer(outIdx, true)
                                        frameCounter.incrementAndGet()
                                    }
                                }
                            } catch (_: Exception) {
                                break
                            }
                        }
                    }

                    val readBuf = ByteArray(65536)
                    var acc = ByteArray(0)

                    while (running && surfaceReady) {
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
                } catch (_: Exception) {
                    // Brief Wi-Fi drop — keep retrying automatically!
                } finally {
                    drainThread?.interrupt()
                    try { videoSocket?.close() } catch (_: Exception) {}
                    try { codec?.stop(); codec?.release() } catch (_: Exception) {}
                    codec = null
                }

                if (running && surfaceReady) {
                    Thread.sleep(600)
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
