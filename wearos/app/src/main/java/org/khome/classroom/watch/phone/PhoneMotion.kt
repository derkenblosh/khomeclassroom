package org.khome.classroom.watch.phone

import android.view.View
import android.view.animation.OvershootInterpolator

object PhoneMotion {
    fun press(view: View, then: () -> Unit = {}) {
        view.animate().cancel()
        view.animate()
            .scaleX(0.9f)
            .scaleY(0.9f)
            .setDuration(70)
            .withEndAction {
                view.animate()
                    .scaleX(1f)
                    .scaleY(1f)
                    .setDuration(140)
                    .setInterpolator(OvershootInterpolator(2.2f))
                    .withEndAction(then)
                    .start()
            }
            .start()
    }
}
