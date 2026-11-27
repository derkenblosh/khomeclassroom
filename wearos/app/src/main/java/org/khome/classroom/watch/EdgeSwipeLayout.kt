package org.khome.classroom.watch

import android.content.Context
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.ViewConfiguration
import android.widget.FrameLayout
import kotlin.math.abs

/**
 * Edge swipes only — the center of the screen stays with the page so pinch-zoom
 * and scrolling still work.
 *
 * Left edge → right: back
 * Top edge → down: home
 * Bottom edge → up: settings
 *
 * [pageMode] is on while a site or video is open: thinner edges and a longer
 * swipe so scrolling a page does not bounce back to the list.
 */
class EdgeSwipeLayout @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
) : FrameLayout(context, attrs) {
    var onSwipeBack: (() -> Unit)? = null
    var onSwipeHome: (() -> Unit)? = null
    var onSwipeSettings: (() -> Unit)? = null
    var pageMode = false
    /** PhoneJr: shorter up/down swipes, thinner edges so the rotary holes stay tappable. */
    var navMode = false

    private val density = resources.displayMetrics.density
    private val slop = ViewConfiguration.get(context).scaledTouchSlop
    private var startX = 0f
    private var startY = 0f
    private var tracking = NONE
    private var fired = false

    private fun edgePx(): Float = when {
        navMode -> 22f * density
        pageMode -> 16f * density
        else -> 36f * density
    }
    private fun firePx(): Float = when {
        navMode -> 40f * density
        pageMode -> 96f * density
        else -> 56f * density
    }
    private fun homeFirePx(): Float = when {
        navMode -> 40f * density
        pageMode -> 120f * density
        else -> 56f * density
    }

    override fun onInterceptTouchEvent(ev: MotionEvent): Boolean {
        if (ev.pointerCount > 1) {
            tracking = NONE
            return false
        }
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                startX = ev.x
                startY = ev.y
                fired = false
                val edge = edgePx()
                tracking = when {
                    ev.x <= edge -> LEFT
                    ev.y <= edge -> TOP
                    ev.y >= height - edge -> BOTTOM
                    else -> NONE
                }
            }
            MotionEvent.ACTION_MOVE -> {
                if (tracking == NONE || fired) return false
                val dx = ev.x - startX
                val dy = ev.y - startY
                if (abs(dx) < slop && abs(dy) < slop) return false
                val stealAt = if (pageMode) firePx() else slop.toFloat()
                val homeAt = if (pageMode) homeFirePx() else slop.toFloat()
                return when (tracking) {
                    LEFT -> dx > stealAt && dx > abs(dy) * 1.4f
                    TOP -> dy > homeAt && dy > abs(dx) * 1.4f
                    BOTTOM -> -dy > stealAt && abs(dy) > abs(dx) * 1.4f
                    else -> false
                }
            }
        }
        return false
    }

    override fun onTouchEvent(ev: MotionEvent): Boolean {
        if (tracking == NONE) return super.onTouchEvent(ev)
        if (ev.pointerCount > 1) {
            tracking = NONE
            return false
        }
        if (ev.actionMasked == MotionEvent.ACTION_MOVE || ev.actionMasked == MotionEvent.ACTION_UP) {
            if (!fired) {
                val dx = ev.x - startX
                val dy = ev.y - startY
                val hit = when (tracking) {
                    LEFT -> dx > firePx() && dx > abs(dy)
                    TOP -> dy > homeFirePx() && dy > abs(dx)
                    BOTTOM -> -dy > firePx() && abs(dy) > abs(dx)
                    else -> false
                }
                if (hit) {
                    fired = true
                    when (tracking) {
                        LEFT -> onSwipeBack?.invoke()
                        TOP -> onSwipeHome?.invoke()
                        BOTTOM -> onSwipeSettings?.invoke()
                    }
                }
            }
        }
        if (ev.actionMasked == MotionEvent.ACTION_UP || ev.actionMasked == MotionEvent.ACTION_CANCEL) {
            tracking = NONE
        }
        return true
    }

    companion object {
        private const val NONE = 0
        private const val LEFT = 1
        private const val TOP = 2
        private const val BOTTOM = 3
    }
}
