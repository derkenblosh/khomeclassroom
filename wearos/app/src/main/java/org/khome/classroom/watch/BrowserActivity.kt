package org.khome.classroom.watch

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.BitmapFactory
import android.graphics.Outline
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.view.LayoutInflater
import android.view.MotionEvent
import android.view.View
import android.view.ViewOutlineProvider
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONObject
import org.mozilla.geckoview.AllowOrDeny
import org.mozilla.geckoview.GeckoResult
import org.mozilla.geckoview.GeckoSession
import org.mozilla.geckoview.GeckoSessionSettings
import org.mozilla.geckoview.GeckoView
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * Full-screen watch browser. Site list is home. Pages fill the round display.
 * Edge swipes: right = back, down = list, up = settings. Pinch or crown to zoom.
 */
class BrowserActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var sites: LinearLayout
    private lateinit var address: EditText
    private lateinit var homePanel: View
    private lateinit var browserHost: FrameLayout
    private lateinit var swipe: EdgeSwipeLayout
    private var geckoView: GeckoView? = null
    private var session: GeckoSession? = null
    private val io = Executors.newSingleThreadExecutor()
    private var pendingId: Int? = null
    private var canGoBack = false
    @Volatile
    private var allowedOnce: String? = null
    private var lastUrl: String? = null
    private var lastNavAt = 0L
    private var killReloads = 0
    private var pageScale = 1f
    private var screenLock: PowerManager.WakeLock? = null
    private val iconCache = HashMap<String, android.graphics.Bitmap>()
    private val backCallback = OnBackInvokedCallback { goBackOrHome() }
    private val uiHandler = Handler(Looper.getMainLooper())
    private val bedtimeTick = object : Runnable {
        override fun run() {
            enforceBedtime()
            uiHandler.postDelayed(this, 30_000L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS)
        setContentView(R.layout.activity_browser)
        GuardService.start(this)
        status = findViewById(R.id.status)
        sites = findViewById(R.id.sites)
        address = findViewById(R.id.address)
        homePanel = findViewById(R.id.homePanel)
        browserHost = findViewById(R.id.browserHost)
        swipe = findViewById(R.id.swipeRoot)
        swipe.onSwipeBack = { goBackOrHome() }
        swipe.onSwipeHome = { showHome() }
        swipe.onSwipeSettings = {
            startActivity(Intent(this, MainActivity::class.java))
        }
        findViewById<Button>(R.id.btnGo).setOnClickListener { askTyped() }
        address.setOnEditorActionListener { _, action, _ ->
            if (action == EditorInfo.IME_ACTION_GO) {
                askTyped()
                true
            } else {
                false
            }
        }
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(
                OnBackInvokedDispatcher.PRIORITY_DEFAULT,
                backCallback,
            )
        }
        handleLaunch(intent)
        loadSites()
        uiHandler.post(bedtimeTick)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleLaunch(intent)
    }

    private fun handleLaunch(intent: Intent?) {
        if (!WebHours.isOpen(this)) {
            showBedtimeHome()
            return
        }
        val launch = intent?.data?.toString()?.takeIf { it.isNotBlank() }
            ?: intent?.getStringExtra(EXTRA_OPEN_URL)?.takeIf { it.isNotBlank() }
        if (launch.isNullOrBlank()) return
        address.setText(launch)
        checkSite(launch, launch)
    }

    override fun onResume() {
        super.onResume()
        GuardService.start(this)
        enforceBedtime()
        if (homePanel.visibility == View.VISIBLE) loadSites()
        if (browserHost.visibility == View.VISIBLE) keepScreenOn(true)
        pendingId?.let { poll(it) }
        uiHandler.removeCallbacks(bedtimeTick)
        uiHandler.postDelayed(bedtimeTick, 30_000L)
    }

    override fun onPause() {
        uiHandler.removeCallbacks(bedtimeTick)
        if (homePanel.visibility == View.VISIBLE) keepScreenOn(false)
        super.onPause()
    }

    override fun onDestroy() {
        keepScreenOn(false)
        super.onDestroy()
    }

    override fun onBackPressed() {
        if (browserHost.visibility == View.VISIBLE) {
            goBackOrHome()
            return
        }
    }

    override fun onGenericMotionEvent(event: MotionEvent): Boolean {
        if (browserHost.visibility == View.VISIBLE && event.action == MotionEvent.ACTION_SCROLL) {
            val delta = event.getAxisValue(MotionEvent.AXIS_SCROLL)
            if (delta != 0f) {
                bumpZoom(if (delta > 0) 1.12f else 1 / 1.12f)
                return true
            }
        }
        return super.onGenericMotionEvent(event)
    }

    private fun isStickyStatus(): Boolean {
        val text = status.text?.toString() ?: return false
        return text.startsWith("Blocked") || text.startsWith("Asking") ||
            text.startsWith("Request") || text.contains("YouTube browsing")
    }

    private fun enforceBedtime() {
        if (WebHours.isOpen(this)) return
        if (browserHost.visibility == View.VISIBLE) {
            resetSession()
            showBedtimeHome()
        } else if (homePanel.visibility == View.VISIBLE) {
            status.visibility = View.VISIBLE
            status.text = WebHours.closedMessage(this)
            sites.removeAllViews()
        }
    }

    private fun showBedtimeHome() {
        swipe.pageMode = false
        keepScreenOn(false)
        resetZoom()
        browserHost.visibility = View.GONE
        homePanel.visibility = View.VISIBLE
        status.visibility = View.VISIBLE
        status.text = WebHours.closedMessage(this)
        sites.removeAllViews()
    }

    private fun loadSites() {
        if (!WebHours.isOpen(this)) {
            showBedtimeHome()
            return
        }
        if (!isStickyStatus()) {
            status.visibility = View.VISIBLE
            status.text = "Loading…"
        }
        io.execute {
            val data = Gate.get("/gate/api/v1/portal/sites?device=" + enc(Gate.device))
            runOnUiThread {
                sites.removeAllViews()
                if (data == null) {
                    status.visibility = View.VISIBLE
                    status.text = "Could not reach the classroom server."
                    return@runOnUiThread
                }
                if (data.optBoolean("closed", false) || data.has("web_hours")) {
                    WebHours.replaceFromJson(this, data.optJSONObject("web_hours"))
                }
                if (data.optBoolean("closed", false) || !WebHours.isOpen(this)) {
                    showBedtimeHome()
                    val msg = data.optString("message").ifBlank { WebHours.closedMessage(this) }
                    if (msg.isNotBlank()) status.text = msg
                    return@runOnUiThread
                }
                val cats = data.optJSONArray("categories")
                if (cats == null || cats.length() == 0) {
                    status.visibility = View.VISIBLE
                    status.text = "No watch sites yet."
                    return@runOnUiThread
                }
                status.visibility = if (isStickyStatus()) View.VISIBLE else View.GONE
                val inflater = LayoutInflater.from(this)
                for (i in 0 until cats.length()) {
                    val cat = cats.optJSONObject(i) ?: continue
                    val header = TextView(this)
                    header.text = cat.optString("label")
                    header.textSize = 12f
                    header.setTextColor(0xFFFFFFFF.toInt())
                    header.setPadding(0, 12, 0, 4)
                    header.gravity = android.view.Gravity.CENTER
                    header.setTypeface(header.typeface, android.graphics.Typeface.BOLD)
                    sites.addView(header)
                    val list = cat.optJSONArray("sites") ?: continue
                    for (j in 0 until list.length()) {
                        val site = list.optJSONObject(j) ?: continue
                        val name = site.optString("name").ifBlank { site.optString("host") }
                        val href = site.optString("href")
                        val icon = site.optString("icon")
                        val host = site.optString("host")
                        val tile = inflater.inflate(R.layout.item_site_tile, sites, false)
                        tile.findViewById<TextView>(R.id.label).text = name
                        val image = tile.findViewById<ImageView>(R.id.icon)
                        roundIcon(image)
                        val iconUrl = iconUrl(icon, host, href)
                        bindIcon(image, iconUrl, name)
                        tile.setOnClickListener { checkSite(href, name) }
                        sites.addView(tile)
                    }
                }
            }
        }
    }

    private fun iconUrl(icon: String, host: String, href: String): String {
        if (icon.startsWith("http://") || icon.startsWith("https://")) return icon
        if (icon.startsWith("/")) return "https://${Gate.host}$icon"
        val video = youtubeId(href)
        if (video != null) return "https://i.ytimg.com/vi/$video/mqdefault.jpg"
        if (host.isNotBlank()) return "https://${Gate.host}/gate/icon/${enc(host)}"
        return ""
    }

    private fun roundIcon(image: ImageView) {
        image.clipToOutline = true
        image.outlineProvider = object : ViewOutlineProvider() {
            override fun getOutline(view: View, outline: Outline) {
                outline.setOval(0, 0, view.width, view.height)
            }
        }
    }

    private fun bindIcon(image: ImageView, url: String, name: String) {
        if (url.isBlank()) {
            image.setImageDrawable(null)
            return
        }
        iconCache[url]?.let {
            image.setImageBitmap(it)
            return
        }
        io.execute {
            val bmp = fetchBitmap(url)
            if (bmp != null) {
                iconCache[url] = bmp
                image.post { image.setImageBitmap(bmp) }
            } else {
                image.post { image.setImageDrawable(letterIcon(name)) }
            }
        }
    }

    private fun letterIcon(name: String): android.graphics.drawable.Drawable {
        val letter = name.trim().firstOrNull()?.uppercaseChar()?.toString() ?: "?"
        val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
            color = 0xFFE8F1F8.toInt()
            textAlign = android.graphics.Paint.Align.CENTER
            textSize = 28f * resources.displayMetrics.density
            typeface = android.graphics.Typeface.DEFAULT_BOLD
        }
        val size = (56 * resources.displayMetrics.density).toInt()
        val bmp = android.graphics.Bitmap.createBitmap(size, size, android.graphics.Bitmap.Config.ARGB_8888)
        val canvas = android.graphics.Canvas(bmp)
        canvas.drawColor(0xFF4F378B.toInt())
        val y = size / 2f - (paint.descent() + paint.ascent()) / 2f
        canvas.drawText(letter, size / 2f, y, paint)
        return android.graphics.drawable.BitmapDrawable(resources, bmp)
    }

    private fun fetchBitmap(url: String): android.graphics.Bitmap? {
        return try {
            val conn = (URL(url).openConnection() as HttpURLConnection).apply {
                connectTimeout = 8000
                readTimeout = 8000
                instanceFollowRedirects = true
            }
            conn.inputStream.use { BitmapFactory.decodeStream(it) }
        } catch (_: Exception) {
            null
        }
    }

    private fun askTyped() {
        var raw = address.text.toString().trim()
        if (raw.isEmpty()) return
        if (!raw.contains("://")) raw = "https://$raw"
        checkSite(raw, raw)
    }

    private fun checkSite(url: String, name: String) {
        if (url.isBlank()) return
        if (!WebHours.isOpen(this)) {
            showBedtimeHome()
            return
        }
        val dest = absoluteUrl(url)
        if (rewriteYoutube(dest) != null) {
            openPage(dest, name)
            return
        }
        android.util.Log.i("ClassroomWatch", "checkSite $name $dest")
        status.visibility = View.VISIBLE
        status.text = "Checking $name…"
        io.execute {
            val decision = Gate.post(
                "/gate/api/v1/url-check",
                JSONObject().put("url", dest).put("device", Gate.device),
            )?.optString("decision").orEmpty().ifBlank { "ask" }
            runOnUiThread {
                when (decision) {
                    "allow" -> openPage(dest, name)
                    "block" -> {
                        if (!WebHours.isOpen(this)) showBedtimeHome()
                        else status.text = "Blocked: $name"
                    }
                    else -> {
                        status.text = "Asking a parent for $name…"
                        askUrl(dest)
                    }
                }
            }
        }
    }

    private fun askUrl(url: String) {
        status.text = "Sending request…"
        io.execute {
            val body = Gate.postPublic(
                "/gate/api/v1/requests",
                JSONObject().put("url", url).put("device", Gate.device),
            )
            runOnUiThread {
                if (body == null) {
                    status.text = "Could not send the site request."
                    return@runOnUiThread
                }
                pendingId = body.optInt("id").takeIf { it > 0 }
                status.text = "Request sent. Keep this open."
                pendingId?.let { poll(it) }
            }
        }
    }

    private fun poll(id: Int) {
        io.execute {
            val row = Gate.get("/gate/api/v1/requests/$id") ?: return@execute
            if (row.optString("status") != "decided") {
                status.postDelayed({ if (pendingId == id) poll(id) }, 3000)
                return@execute
            }
            val decision = row.optString("decision")
            runOnUiThread {
                pendingId = null
                if (decision == "block") {
                    status.text = "That site is blocked."
                } else {
                    val url = row.optString("url")
                    if (url.isNotBlank()) openPage(url, url) else status.text = "Approved."
                }
                if (homePanel.visibility == View.VISIBLE) loadSites()
            }
        }
    }

    private fun openPage(url: String, name: String) {
        if (!WebHours.isOpen(this)) {
            showBedtimeHome()
            return
        }
        val dest = rewriteYoutube(url) ?: url
        if (isYoutubeBrowse(dest)) {
            status.visibility = View.VISIBLE
            status.text = "YouTube browsing is not allowed. Ask for a specific video."
            return
        }
        allowedOnce = dest
        lastUrl = dest
        android.util.Log.i("ClassroomWatch", "openPage $name $dest")
        showBrowser()
        val sess = ensureSession()
        if (sess == null) {
            status.text = GeckoEngine.lastError ?: "Browser engine failed to start on this watch."
            showHome()
            return
        }
        sess.loadUri(dest)
    }

    private fun ensureSession(): GeckoSession? {
        session?.let { return it }
        val runtime = GeckoEngine.runtime(this) ?: return null
        return try {
            val view = geckoView ?: GeckoView(this).also {
                it.layoutParams = FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT,
                )
                it.isNestedScrollingEnabled = true
                browserHost.addView(it)
                geckoView = it
            }
            val settings = GeckoSessionSettings.Builder()
                .userAgentMode(GeckoSessionSettings.USER_AGENT_MODE_MOBILE)
                .viewportMode(GeckoSessionSettings.VIEWPORT_MODE_MOBILE)
                .allowJavascript(true)
                .build()
            val sess = GeckoSession(settings)
            sess.navigationDelegate = object : GeckoSession.NavigationDelegate {
                override fun onLoadRequest(
                    session: GeckoSession,
                    request: GeckoSession.NavigationDelegate.LoadRequest,
                ): GeckoResult<AllowOrDeny> = gateLoad(request.uri)

                override fun onNewSession(
                    session: GeckoSession,
                    uri: String,
                ): GeckoResult<GeckoSession>? {
                    session.loadUri(uri)
                    return GeckoResult.fromValue(null)
                }

                override fun onCanGoBack(session: GeckoSession, canGoBack: Boolean) {
                    this@BrowserActivity.canGoBack = canGoBack
                }

                override fun onLocationChange(
                    session: GeckoSession,
                    url: String?,
                    perms: MutableList<GeckoSession.PermissionDelegate.ContentPermission>,
                    hasUserGesture: Boolean,
                ) {
                    if (!url.isNullOrBlank() && !isWatchHome(url)) lastUrl = url
                }
            }
            sess.progressDelegate = object : GeckoSession.ProgressDelegate {
                override fun onPageStop(session: GeckoSession, success: Boolean) {
                    if (success) killReloads = 0
                }
            }
            sess.contentDelegate = object : GeckoSession.ContentDelegate {
                override fun onCrash(session: GeckoSession) {
                    runOnUiThread { recoverSession("Page crashed.") }
                }

                override fun onKill(session: GeckoSession) {
                    runOnUiThread { recoverSession("Page was closed.") }
                }
            }
            sess.permissionDelegate = object : GeckoSession.PermissionDelegate {
                override fun onContentPermissionRequest(
                    session: GeckoSession,
                    perm: GeckoSession.PermissionDelegate.ContentPermission,
                ): GeckoResult<Int> =
                    GeckoResult.fromValue(GeckoSession.PermissionDelegate.ContentPermission.VALUE_DENY)
            }
            sess.open(runtime)
            view.setSession(sess)
            session = sess
            sess
        } catch (e: Throwable) {
            status.text = e.javaClass.simpleName + ": " + (e.message ?: "could not open page")
            null
        }
    }

    private fun recoverSession(message: String) {
        val retry = lastUrl
        resetSession()
        if (retry != null && killReloads < 2 && browserHost.visibility == View.VISIBLE) {
            killReloads++
            android.util.Log.i("ClassroomWatch", "reload after kill $killReloads $retry")
            openPage(retry, retry)
            return
        }
        status.visibility = View.VISIBLE
        status.text = message
        showHome()
    }

    private fun resetSession() {
        try {
            geckoView?.releaseSession()
        } catch (_: Exception) {
        }
        try {
            session?.close()
        } catch (_: Exception) {
        }
        session = null
        canGoBack = false
    }

    private fun gateLoad(uri: String): GeckoResult<AllowOrDeny> {
        if (!WebHours.isOpen(this)) {
            runOnUiThread { showBedtimeHome() }
            return GeckoResult.fromValue(AllowOrDeny.DENY)
        }
        if (isWatchHome(uri)) {
            runOnUiThread { showHome() }
            return GeckoResult.fromValue(AllowOrDeny.DENY)
        }
        if (uri.isBlank() || isInternal(uri) || isClassroomGate(uri) || isYoutubePlayerAsset(uri)) {
            return GeckoResult.fromValue(AllowOrDeny.ALLOW)
        }
        if (isYoutubeBrowse(uri)) {
            return GeckoResult.fromValue(AllowOrDeny.DENY)
        }
        val rewritten = rewriteYoutube(uri)
        if (rewritten != null && rewritten != uri) {
            runOnUiThread { session?.loadUri(rewritten) }
            return GeckoResult.fromValue(AllowOrDeny.DENY)
        }
        if (sameUrl(uri, allowedOnce) || sameHost(uri, allowedOnce) || sameHost(uri, lastUrl)) {
            return GeckoResult.fromValue(AllowOrDeny.ALLOW)
        }
        val result = GeckoResult<AllowOrDeny>()
        io.execute {
            val decision = Gate.post(
                "/gate/api/v1/url-check",
                JSONObject().put("url", uri).put("device", Gate.device),
            )?.optString("decision").orEmpty().ifBlank { "ask" }
            when (decision) {
                "allow" -> {
                    allowedOnce = uri
                    result.complete(AllowOrDeny.ALLOW)
                }
                "block" -> result.complete(AllowOrDeny.DENY)
                else -> {
                    result.complete(AllowOrDeny.DENY)
                    runOnUiThread { askUrl(uri) }
                }
            }
        }
        return result
    }

    private fun showBrowser() {
        homePanel.visibility = View.GONE
        browserHost.visibility = View.VISIBLE
        swipe.pageMode = true
        keepScreenOn(true)
    }

    private fun showHome() {
        swipe.pageMode = false
        keepScreenOn(false)
        resetZoom()
        browserHost.visibility = View.GONE
        homePanel.visibility = View.VISIBLE
        loadSites()
    }

    private fun goBackOrHome() {
        val now = SystemClock.uptimeMillis()
        if (now - lastNavAt < 450) return
        lastNavAt = now
        val sess = session
        if (browserHost.visibility == View.VISIBLE && canGoBack && sess != null) {
            sess.goBack()
            return
        }
        if (browserHost.visibility == View.VISIBLE) {
            showHome()
        }
    }

    private fun keepScreenOn(on: Boolean) {
        if (on) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            if (screenLock?.isHeld == true) return
            try {
                val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
                @Suppress("DEPRECATION")
                val lock = pm.newWakeLock(
                    PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ON_AFTER_RELEASE,
                    "classroom:watch-browse",
                )
                lock.setReferenceCounted(false)
                lock.acquire(3 * 60 * 60 * 1000L)
                screenLock = lock
            } catch (_: Exception) {
            }
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            try {
                if (screenLock?.isHeld == true) screenLock?.release()
            } catch (_: Exception) {
            }
            screenLock = null
        }
    }

    private fun bumpZoom(factor: Float) {
        pageScale = (pageScale * factor).coerceIn(1f, 3.2f)
        applyZoom()
    }

    private fun resetZoom() {
        pageScale = 1f
        applyZoom()
    }

    private fun applyZoom() {
        val view = geckoView ?: return
        view.pivotX = view.width / 2f
        view.pivotY = view.height / 2f
        view.scaleX = pageScale
        view.scaleY = pageScale
    }

    private fun rewriteYoutube(url: String): String? {
        val id = youtubeId(url) ?: return null
        return "https://${Gate.host}/gate/youtube/?v=$id&device=${enc(Gate.device)}&embed=1"
    }

    private fun youtubeId(url: String): String? {
        return try {
            val uri = Uri.parse(url)
            val host = uri.host?.lowercase()?.removePrefix("www.") ?: return null
            when {
                host == "youtu.be" -> uri.pathSegments.firstOrNull()
                host.contains("youtube.com") -> uri.getQueryParameter("v")
                    ?: uri.pathSegments.let {
                        if (it.getOrNull(0) in listOf("embed", "shorts", "live")) it.getOrNull(1) else null
                    }
                else -> null
            }
        } catch (_: Exception) {
            null
        }
    }

    private fun isYoutubeBrowse(url: String): Boolean {
        if (isYoutubePlayerAsset(url)) return false
        return try {
            val host = Uri.parse(url).host?.lowercase()?.removePrefix("www.") ?: return false
            host.contains("youtube.com") && youtubeId(url) == null
        } catch (_: Exception) {
            false
        }
    }

    private fun isYoutubePlayerAsset(url: String): Boolean {
        return try {
            val uri = Uri.parse(url)
            val host = uri.host?.lowercase()?.removePrefix("www.") ?: return false
            val path = uri.path ?: ""
            host.endsWith("youtube-nocookie.com") ||
                host.endsWith("ytimg.com") ||
                host.endsWith("googlevideo.com") ||
                host.endsWith("ggpht.com") ||
                host == "youtube.googleapis.com" ||
                (host.contains("youtube.com") && (
                    path.contains("iframe_api") ||
                        path.contains("/s/player") ||
                        path.startsWith("/embed/") ||
                        path.contains("www-widgetapi")
                    ))
        } catch (_: Exception) {
            false
        }
    }

    private fun isWatchHome(uri: String): Boolean {
        if (uri.startsWith("about:classroom-home")) return true
        return try {
            val parsed = Uri.parse(uri)
            val path = parsed.path ?: return false
            isClassroomGate(uri) && (path == "/gate/watch-home" || path == "/gate/watch-home/")
        } catch (_: Exception) {
            false
        }
    }

    private fun isInternal(uri: String): Boolean {
        val scheme = Uri.parse(uri).scheme?.lowercase() ?: return false
        return scheme == "about" || scheme == "blob" || scheme == "data" || scheme == "resource"
    }

    private fun isClassroomGate(uri: String): Boolean {
        val host = Uri.parse(uri).host?.lowercase() ?: return false
        return host == Gate.host.lowercase()
    }

    private fun sameUrl(a: String, b: String?): Boolean {
        if (b.isNullOrBlank()) return false
        return a.substringBefore('#') == b.substringBefore('#')
    }

    private fun sameHost(a: String, b: String?): Boolean {
        if (b.isNullOrBlank()) return false
        val ha = hostOf(a) ?: return false
        val hb = hostOf(b) ?: return false
        return ha == hb || ha.endsWith(".$hb") || hb.endsWith(".$ha")
    }

    private fun hostOf(url: String): String? {
        return try {
            Uri.parse(url).host?.lowercase()?.removePrefix("www.")
        } catch (_: Exception) {
            null
        }
    }

    private fun absoluteUrl(url: String): String {
        if (url.startsWith("/")) return "https://${Gate.host}$url"
        return url
    }

    private fun enc(value: String): String = java.net.URLEncoder.encode(value, "UTF-8")

    companion object {
        const val EXTRA_OPEN_URL = "open_url"
    }
}
