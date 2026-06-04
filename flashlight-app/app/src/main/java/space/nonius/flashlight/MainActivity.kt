package space.nonius.flashlight

import android.content.Context
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.os.Build
import android.os.Bundle
import android.widget.SeekBar
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import space.nonius.flashlight.databinding.ActivityMainBinding

class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding
    private lateinit var cameraManager: CameraManager
    private var cameraId: String? = null
    private var maxStrengthLevel: Int = 1
    private var isFlashlightOn = false
    private val supportsVariableBrightness = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU

    private val torchCallback = object : CameraManager.TorchCallback() {
        override fun onTorchModeChanged(id: String, enabled: Boolean) {
            if (id == cameraId) {
                isFlashlightOn = enabled
                runOnUiThread { updateToggleButton() }
            }
        }

        override fun onTorchStrengthLevelChanged(id: String, newStrengthLevel: Int) {
            if (id == cameraId) {
                runOnUiThread {
                    val progress = if (maxStrengthLevel > 1) {
                        ((newStrengthLevel - 1).toFloat() / (maxStrengthLevel - 1) * 100).toInt()
                    } else 100
                    binding.seekbarBrightness.progress = progress
                    binding.tvBrightnessValue.text = "$newStrengthLevel / $maxStrengthLevel"
                }
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        cameraManager = getSystemService(Context.CAMERA_SERVICE) as CameraManager
        initCamera()
        setupUI()
    }

    private fun initCamera() {
        try {
            for (id in cameraManager.cameraIdList) {
                val chars = cameraManager.getCameraCharacteristics(id)
                val hasFlash = chars.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) ?: false
                if (hasFlash) {
                    cameraId = id
                    if (supportsVariableBrightness) {
                        @Suppress("NewApi")
                        maxStrengthLevel = chars.get(
                            CameraCharacteristics.FLASH_INFO_STRENGTH_MAXIMUM_LEVEL
                        ) ?: 1
                    }
                    break
                }
            }
        } catch (e: Exception) {
            showError("Камера недоступна: ${e.message}")
        }

        if (cameraId == null) {
            showError("Фонарик не найден на этом устройстве")
            binding.btnToggle.isEnabled = false
            binding.seekbarBrightness.isEnabled = false
        }
    }

    private fun setupUI() {
        val hasVariableBrightness = supportsVariableBrightness && maxStrengthLevel > 1

        if (hasVariableBrightness) {
            binding.tvMaxLevel.text = maxStrengthLevel.toString()
            binding.tvBrightnessValue.text = "1 / $maxStrengthLevel"
            binding.tvAndroidVersion.text = "Android 13+ — управление яркостью доступно"
        } else {
            binding.tvAndroidVersion.text = if (!supportsVariableBrightness) {
                "Android ${Build.VERSION.RELEASE} — регулировка яркости требует Android 13+"
            } else {
                "Устройство не поддерживает регулировку яркости фонарика"
            }
            binding.seekbarBrightness.isEnabled = false
            binding.tvBrightnessNote.text = "Только включение/выключение"
        }

        binding.btnToggle.setOnClickListener {
            toggleFlashlight()
        }

        binding.seekbarBrightness.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(seekBar: SeekBar, progress: Int, fromUser: Boolean) {
                if (fromUser && isFlashlightOn) {
                    applyBrightness(progress)
                }
            }

            override fun onStartTrackingTouch(seekBar: SeekBar) {
                if (!isFlashlightOn) toggleFlashlight()
            }

            override fun onStopTrackingTouch(seekBar: SeekBar) {}
        })

        cameraManager.registerTorchCallback(torchCallback, null)
    }

    private fun toggleFlashlight() {
        val id = cameraId ?: return
        try {
            if (isFlashlightOn) {
                cameraManager.setTorchMode(id, false)
            } else {
                if (supportsVariableBrightness && maxStrengthLevel > 1) {
                    @Suppress("NewApi")
                    val level = progressToLevel(binding.seekbarBrightness.progress)
                    cameraManager.turnOnTorchWithStrengthLevel(id, level)
                } else {
                    cameraManager.setTorchMode(id, true)
                }
            }
        } catch (e: Exception) {
            showError("Ошибка: ${e.message}")
        }
    }

    private fun applyBrightness(progress: Int) {
        val id = cameraId ?: return
        if (!supportsVariableBrightness || maxStrengthLevel <= 1) return
        try {
            @Suppress("NewApi")
            val level = progressToLevel(progress)
            cameraManager.turnOnTorchWithStrengthLevel(id, level)
            binding.tvBrightnessValue.text = "$level / $maxStrengthLevel"
        } catch (e: Exception) {
            showError("Ошибка яркости: ${e.message}")
        }
    }

    // Maps 0-100 slider progress to 1..maxStrengthLevel
    private fun progressToLevel(progress: Int): Int {
        if (maxStrengthLevel <= 1) return 1
        return (1 + (progress.toFloat() / 100f * (maxStrengthLevel - 1)).toInt())
            .coerceIn(1, maxStrengthLevel)
    }

    private fun updateToggleButton() {
        binding.btnToggle.text = if (isFlashlightOn) "Выключить фонарик" else "Включить фонарик"
        binding.btnToggle.setBackgroundColor(
            if (isFlashlightOn)
                getColor(R.color.torch_on)
            else
                getColor(R.color.torch_off)
        )
        binding.ivFlashlightIcon.setImageResource(
            if (isFlashlightOn) R.drawable.ic_flashlight_on else R.drawable.ic_flashlight
        )
    }

    private fun showError(msg: String) {
        Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
    }

    override fun onDestroy() {
        super.onDestroy()
        cameraManager.unregisterTorchCallback(torchCallback)
        cameraId?.let {
            try { cameraManager.setTorchMode(it, false) } catch (_: Exception) {}
        }
    }
}
