package org.khome.classroom.watch.phone

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.View
import android.view.animation.AccelerateInterpolator
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.sin

/**
 * Vintage rotary plate. 1 sits near 3 o'clock; digits run counter-clockwise;
 * the finger stop sits at about 4:30. Pull clockwise, then the plate springs back.
 */
class RotaryDialView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
) : View(context, attrs) {

    var onCall: (String) -> Unit = {}
    var onNumberChanged: (String) -> Unit = {}

    private val digits = intArrayOf(1, 2, 3, 4, 5, 6, 7, 8, 9, 0)
    private val holeAngles = FloatArray(10)
    private val holeStep = 32f
    private val stopAngle = 38f
    private val firstHole = -8f

    private var cx = 0f
    private var cy = 0f
    private var plateR = 0f
    private var holeR = 0f
    private var holeOrbit = 0f
    private var hubR = 0f

    private var plateRotation = 0f
    private var grabbing = false
    private var grabDigit = -1
    private var grabStartTouch = 0f
    private var grabStartPlate = 0f
    private var maxPull = 0f
    private var lastTickPulse = 0
    private var returnAnim: ValueAnimator? = null

    private val number = StringBuilder()

    private val platePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF2A2A2E.toInt()
        style = Paint.Style.FILL
    }
    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF3A3842.toInt()
        style = Paint.Style.STROKE
        strokeWidth = 6f
    }
    private val holePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF0A0A0C.toInt()
    }
    private val holeEdge = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF4A4754.toInt()
        style = Paint.Style.STROKE
        strokeWidth = 2.5f
    }
    private val digitPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFF2EDF7.toInt()
        textAlign = Paint.Align.CENTER
        typeface = Typeface.DEFAULT_BOLD
    }
    private val stopPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFC5CAD3.toInt()
    }
    private val stopDark = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF8B919C.toInt()
    }
    private val hubPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF1C1B21.toInt()
    }
    private val delPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFE46962.toInt()
    }
    private val callPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF3DDC84.toInt()
    }
    private val iconPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFFFFFFF.toInt()
        style = Paint.Style.STROKE
        strokeWidth = 4.5f
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val displayPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFE6E1E8.toInt()
        textAlign = Paint.Align.CENTER
        typeface = Typeface.DEFAULT_BOLD
    }
    private val displayBg = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF2C2A33.toInt()
    }
    private val displayRect = RectF()
    private val stopPath = Path()

    init {
        for (i in digits.indices) {
            holeAngles[i] = firstHole - i * holeStep
        }
        isClickable = true
    }

    fun number(): String = number.toString()

    fun setNumber(value: String) {
        number.setLength(0)
        number.append(value.filter { it.isDigit() }.take(16))
        onNumberChanged(number.toString())
        invalidate()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        cx = w / 2f
        cy = h / 2f
        val d = min(w, h).toFloat()
        plateR = d * 0.47f
        holeR = d * 0.048f
        holeOrbit = d * 0.355f
        hubR = d * 0.24f
        digitPaint.textSize = d * 0.058f
        displayPaint.textSize = d * 0.055f
        ringPaint.strokeWidth = d * 0.012f
        buildStop()
    }

    private fun buildStop() {
        stopPath.reset()
        val inner = holeOrbit + holeR + 8f
        val outer = plateR + 8f
        val a0 = Math.toRadians((stopAngle - 8).toDouble())
        val a1 = Math.toRadians((stopAngle + 8).toDouble())
        val a2 = Math.toRadians(stopAngle.toDouble())
        stopPath.moveTo(cx + cos(a0).toFloat() * inner, cy + sin(a0).toFloat() * inner)
        stopPath.lineTo(cx + cos(a0).toFloat() * outer, cy + sin(a0).toFloat() * outer)
        stopPath.quadTo(
            cx + cos(a2).toFloat() * (outer + 6f),
            cy + sin(a2).toFloat() * (outer + 6f),
            cx + cos(a1).toFloat() * outer,
            cy + sin(a1).toFloat() * outer,
        )
        stopPath.lineTo(cx + cos(a1).toFloat() * inner, cy + sin(a1).toFloat() * inner)
        stopPath.close()
    }

    override fun onDraw(canvas: Canvas) {
        canvas.drawCircle(cx, cy, plateR, platePaint)
        canvas.drawCircle(cx, cy, plateR - 3f, ringPaint)
        canvas.save()
        canvas.rotate(plateRotation, cx, cy)
        for (i in digits.indices) {
            val ang = Math.toRadians(holeAngles[i].toDouble())
            val hx = cx + cos(ang).toFloat() * holeOrbit
            val hy = cy + sin(ang).toFloat() * holeOrbit
            canvas.drawCircle(hx, hy, holeR, holePaint)
            canvas.drawCircle(hx, hy, holeR, holeEdge)
        }
        canvas.restore()
        for (i in digits.indices) {
            val ang = Math.toRadians((holeAngles[i] + plateRotation).toDouble())
            val hx = cx + cos(ang).toFloat() * holeOrbit
            val hy = cy + sin(ang).toFloat() * holeOrbit
            val y = hy - (digitPaint.descent() + digitPaint.ascent()) / 2f
            canvas.drawText(digits[i].toString(), hx, y, digitPaint)
        }
        canvas.drawPath(stopPath, stopPaint)
        val stopTip = holeOrbit + holeR + 14f
        canvas.drawCircle(
            cx + cos(Math.toRadians(stopAngle.toDouble())).toFloat() * stopTip,
            cy + sin(Math.toRadians(stopAngle.toDouble())).toFloat() * stopTip,
            holeR * 0.28f,
            stopDark,
        )
        canvas.drawCircle(cx, cy, hubR, hubPaint)
        val btnR = hubR * 0.28f
        canvas.drawCircle(cx, cy - hubR * 0.52f, btnR, delPaint)
        drawX(canvas, cx, cy - hubR * 0.52f, btnR * 0.42f)
        val shown = number.toString().ifBlank { " " }
        displayPaint.textSize = if (shown.length > 11) hubR * 0.22f else hubR * 0.28f
        val tw = displayPaint.measureText(shown).coerceAtLeast(hubR * 0.9f)
        displayRect.set(cx - tw / 2f - 10f, cy - 16f, cx + tw / 2f + 10f, cy + 16f)
        canvas.drawRoundRect(displayRect, 12f, 12f, displayBg)
        canvas.drawText(shown, cx, cy - (displayPaint.descent() + displayPaint.ascent()) / 2f, displayPaint)
        canvas.drawCircle(cx, cy + hubR * 0.52f, btnR, callPaint)
        drawHandset(canvas, cx, cy + hubR * 0.52f, btnR * 0.5f)
    }

    private fun drawX(canvas: Canvas, x: Float, y: Float, arm: Float) {
        iconPaint.color = 0xFFFFFFFF.toInt()
        canvas.drawLine(x - arm, y - arm, x + arm, y + arm, iconPaint)
        canvas.drawLine(x + arm, y - arm, x - arm, y + arm, iconPaint)
    }

    private fun drawHandset(canvas: Canvas, x: Float, y: Float, s: Float) {
        iconPaint.color = 0xFF00391A.toInt()
        val p = Path()
        p.moveTo(x - s, y - s * 0.15f)
        p.quadTo(x - s * 0.2f, y - s * 0.85f, x + s * 0.15f, y - s * 0.2f)
        p.moveTo(x - s * 0.15f, y + s * 0.2f)
        p.quadTo(x + s * 0.2f, y + s * 0.85f, x + s, y + s * 0.15f)
        canvas.drawPath(p, iconPaint)
        canvas.drawCircle(x - s * 0.75f, y - s * 0.05f, s * 0.28f, iconPaint)
        canvas.drawCircle(x + s * 0.75f, y + s * 0.05f, s * 0.28f, iconPaint)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        val a = touchAngle(event.x, event.y)
        val dist = hypot(event.x - cx, event.y - cy)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                returnAnim?.cancel()
                when {
                    inCircle(event.x, event.y, cx, cy - hubR * 0.52f, hubR * 0.32f) -> {
                        PhoneMotion.press(this) {}
                        deleteLast()
                        return true
                    }
                    inCircle(event.x, event.y, cx, cy + hubR * 0.52f, hubR * 0.32f) -> {
                        PhoneMotion.press(this) {}
                        onCall(number.toString())
                        return true
                    }
                    else -> {
                        val idx = hitHole(event.x, event.y)
                        if (idx >= 0) {
                            grabbing = true
                            grabDigit = digits[idx]
                            grabStartTouch = a
                            grabStartPlate = plateRotation
                            maxPull = requiredRotation(holeAngles[idx])
                            lastTickPulse = 0
                            DialSounds.click(context)
                            parent?.requestDisallowInterceptTouchEvent(true)
                            return true
                        }
                    }
                }
            }
            MotionEvent.ACTION_MOVE -> if (grabbing) {
                val pulled = clockwiseDelta(grabStartTouch, a)
                plateRotation = (grabStartPlate + pulled).coerceIn(0f, maxPull + 8f)
                val pulse = (plateRotation / 32f).toInt()
                if (pulse > lastTickPulse) {
                    lastTickPulse = pulse
                    DialSounds.click(context)
                }
                invalidate()
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (grabbing) {
                grabbing = false
                parent?.requestDisallowInterceptTouchEvent(false)
                val accept = plateRotation > 24f && plateRotation > maxPull * 0.35f
                if (accept) appendDigit(grabDigit)
                springBack()
                return true
            }
        }
        return dist <= plateR || super.onTouchEvent(event)
    }

    private fun appendDigit(digit: Int) {
        if (number.length >= 16) return
        number.append(digit)
        DialSounds.dtmf(context, ('0' + digit))
        onNumberChanged(number.toString())
    }

    private fun deleteLast() {
        if (number.isEmpty()) return
        number.deleteCharAt(number.lastIndex)
        DialSounds.click(context)
        onNumberChanged(number.toString())
        invalidate()
    }

    private fun springBack() {
        val start = plateRotation
        if (start < 0.5f) {
            plateRotation = 0f
            invalidate()
            return
        }
        val pulses = (start / 32f).toInt().coerceAtLeast(1)
        lastTickPulse = pulses
        returnAnim?.cancel()
        returnAnim = ValueAnimator.ofFloat(start, 0f).apply {
            duration = (220L + (start * 4f).toLong()).coerceAtMost(900L)
            interpolator = AccelerateInterpolator(1.4f)
            addUpdateListener { anim ->
                plateRotation = anim.animatedValue as Float
                val pulse = (plateRotation / 32f).toInt()
                if (pulse < lastTickPulse) {
                    lastTickPulse = pulse
                    DialSounds.returnTick(context)
                }
                invalidate()
            }
            start()
        }
    }

    private fun requiredRotation(holeAngle: Float): Float {
        var rot = clockwiseDelta(holeAngle, stopAngle)
        if (rot < 28f) rot += 360f
        return rot
    }

    private fun hitHole(x: Float, y: Float): Int {
        for (i in digits.indices) {
            val ang = Math.toRadians((holeAngles[i] + plateRotation).toDouble())
            val hx = cx + cos(ang).toFloat() * holeOrbit
            val hy = cy + sin(ang).toFloat() * holeOrbit
            if (hypot(x - hx, y - hy) <= holeR * 1.35f) return i
        }
        return -1
    }

    private fun touchAngle(x: Float, y: Float): Float {
        val deg = Math.toDegrees(atan2((y - cy).toDouble(), (x - cx).toDouble())).toFloat()
        return (deg + 360f) % 360f
    }

    private fun clockwiseDelta(from: Float, to: Float): Float = (to - from + 360f) % 360f

    private fun inCircle(x: Float, y: Float, ox: Float, oy: Float, r: Float) =
        hypot(x - ox, y - oy) <= r
}
