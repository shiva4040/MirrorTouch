package com.touchlink.app

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.SocketTimeoutException
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {

    private lateinit var etIp: EditText
    private lateinit var tvStatus: TextView
    private lateinit var btnConnect: Button
    private lateinit var btnDiscover: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        etIp = findViewById(R.id.etIp)
        tvStatus = findViewById(R.id.tvStatus)
        btnConnect = findViewById(R.id.btnConnect)
        btnDiscover = findViewById(R.id.btnDiscover)

        // Smooth staggered entrance animations
        val tvBadge = findViewById<android.view.View>(R.id.tvBadge)
        val headerBox = findViewById<android.view.View>(R.id.headerBox)
        val cardBox = findViewById<android.view.View>(R.id.cardBox)
        tvBadge.alpha = 0f
        tvBadge.translationY = -16f
        tvBadge.animate().alpha(1f).translationY(0f).setDuration(360).start()

        headerBox.alpha = 0f
        headerBox.translationY = -20f
        headerBox.animate().alpha(1f).translationY(0f).setStartDelay(80).setDuration(400).start()

        cardBox.alpha = 0f
        cardBox.scaleX = 0.94f
        cardBox.scaleY = 0.94f
        cardBox.animate().alpha(1f).scaleX(1f).scaleY(1f).setStartDelay(160).setDuration(420)
            .setInterpolator(android.view.animation.DecelerateInterpolator()).start()

        val prefs = getSharedPreferences("touchlink", Context.MODE_PRIVATE)
        val savedIp = prefs.getString("last_ip", "192.168.137.1") ?: "192.168.137.1"
        etIp.setText(savedIp)

        // Ask microphone permission upfront so tablet mic streaming works smoothly
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.RECORD_AUDIO), 101)
        }

        btnConnect.setOnClickListener { view ->
            view.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            val ip = etIp.text.toString().trim()
            if (ip.isEmpty()) {
                tvStatus.text = "Please enter your laptop IP address."
                return@setOnClickListener
            }
            prefs.edit().putString("last_ip", ip).apply()
            val intent = Intent(this, StreamActivity::class.java)
            intent.putExtra("host", ip)
            startActivity(intent)
        }

        btnDiscover.setOnClickListener { view ->
            view.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            discoverLaptop()
        }
    }

    private fun discoverLaptop() {
        tvStatus.text = "Searching local Wi-Fi / Hotspot..."
        btnDiscover.isEnabled = false
        thread {
            var foundIp: String? = null
            var foundName: String? = null
            var socket: DatagramSocket? = null
            try {
                socket = DatagramSocket()
                socket.broadcast = true
                socket.soTimeout = 2000

                val msg = "TOUCHLINK_PING".toByteArray(Charsets.UTF_8)
                val targets = listOf("255.255.255.255", "192.168.137.1", "192.168.43.1")
                for (t in targets) {
                    try {
                        val pkt = DatagramPacket(msg, msg.size, InetAddress.getByName(t), 9997)
                        socket.send(pkt)
                    } catch (_: Exception) {}
                }

                val buf = ByteArray(1024)
                val resp = DatagramPacket(buf, buf.size)
                socket.receive(resp)
                val text = String(resp.data, 0, resp.length, Charsets.UTF_8)
                if (text.startsWith("TOUCHLINK_PONG|")) {
                    val parts = text.split("|")
                    foundIp = resp.address.hostAddress
                    foundName = if (parts.size > 1) parts[1] else "Laptop"
                }
            } catch (_: SocketTimeoutException) {
            } catch (e: Exception) {
                runOnUiThread {
                    tvStatus.text = "Search error: ${e.message}"
                }
            } finally {
                socket?.close()
            }

            runOnUiThread {
                btnDiscover.isEnabled = true
                if (foundIp != null) {
                    etIp.setText(foundIp)
                    tvStatus.text = "Found: $foundName ($foundIp)"
                } else {
                    tvStatus.text = "Not found. Make sure server is running and type IP manually."
                }
            }
        }
    }
}
