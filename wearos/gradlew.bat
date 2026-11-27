@echo off
set DIR=%~dp0
if exist "%DIR%\gradle\wrapper\gradle-wrapper.jar" (
  java -jar "%DIR%\gradle\wrapper\gradle-wrapper.jar" %*
) else (
  echo Open this folder in Android Studio to generate the Gradle wrapper and SDK.
  echo Then: gradlew :app:installDebug
  exit /b 1
)
