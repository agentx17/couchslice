; Installer for the Phone Print helper: one user, no administrator rights.
;
; Build the helper first (packaging\build.ps1), then, from the repository root:
;   tools\nsis\nsis-3.13\makensis.exe packaging\installer.nsi
; Output: dist\PhonePrintSetup.exe
;
; It copies the program, adds a Start menu shortcut and an "Installed apps"
; entry. It does not touch settings, the firewall or Windows start-up: the
; helper's own setup window does what the user chooses there. Uninstalling asks
; the helper to remove the router port it forwarded, if any.

Unicode true
!include MUI2.nsh
!include x64.nsh

!define NAME "Phone Print"
!define EXE "PhonePrintHelper.exe"
!define VERSION "1.0.2"
; Override with makensis /DSOURCE=... when the helper was built to another folder
; (for example while a copy in dist\ is running).
!ifndef SOURCE
  !define SOURCE "..\dist\PhonePrintHelper"
!endif
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\PhonePrint"

Name "${NAME}"
OutFile "..\dist\PhonePrintSetup.exe"
RequestExecutionLevel user
; Fixed folder (no folder page): the uninstaller removes only what is put here.
InstallDir "$LOCALAPPDATA\Programs\Phone Print"
SetCompressor /SOLID lzma

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${NAME}"
VIAddVersionKey "FileDescription" "${NAME} setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Copyright 2026 TielGen. MIT License."

!define MUI_WELCOMEPAGE_TEXT "This installs Phone Print for your Windows account only. No administrator password is needed.$\r$\n$\r$\nYou also need Bambu Studio on this PC, signed in, with your printer added."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "..\LICENSE"
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "Start Phone Print now"
!insertmacro MUI_PAGE_FINISH

!define MUI_COMPONENTSPAGE_NODESC
!define MUI_COMPONENTSPAGE_TEXT_TOP "Your settings and saved files are kept unless you tick the box for them. Deleting them also deletes the pairing password and the record of what was sent to the printer."
!insertmacro MUI_UNPAGE_COMPONENTS
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

; A running program's file cannot be opened for writing. Ask for it to be
; closed rather than ending it: it may be in the middle of sending a print.
!macro WaitUntilClosed un
Function ${un}WaitUntilClosed
  check:
    IfFileExists "$INSTDIR\${EXE}" 0 done
    ClearErrors
    FileOpen $0 "$INSTDIR\${EXE}" a
    IfErrors running
    FileClose $0
    Goto done
  running:
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Phone Print is running.$\r$\n$\r$\nClose its window, then press Retry. If it says it is busy, wait until it has finished." /SD IDCANCEL IDRETRY check
    Abort
  done:
FunctionEnd
!macroend
!insertmacro WaitUntilClosed ""
!insertmacro WaitUntilClosed "un."

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Phone Print needs 64-bit Windows." /SD IDOK
    Abort
  ${EndIf}
  ; Elevated, it could install for another account, and "Start now" would
  ; start a helper that refuses to run. Same test as the helper's.
  System::Call 'shell32::IsUserAnAdmin()i.r0'
  ${If} $0 <> 0
    MessageBox MB_ICONSTOP "This installer is running as administrator, and Phone Print cannot work that way.$\r$\n$\r$\nIf you chose $\"Run as administrator$\", close this and double-click the installer normally.$\r$\n$\r$\nIf you see this message again, Windows gives every program administrator rights on this account (the built-in Administrator account, or User Account Control switched off). Phone Print needs a normal Windows account with User Account Control (UAC) on. Ask whoever looks after this PC." /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

Section "Install"
  Call WaitUntilClosed
  SetShellVarContext current
  ; Leave no files of an older version behind.
  IfFileExists "$INSTDIR\${EXE}" 0 +2
    RMDir /r "$INSTDIR\_internal"
  SetOutPath "$INSTDIR"
  File /r "${SOURCE}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${NAME}.lnk" "$INSTDIR\${EXE}"

  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
SectionEnd

Section "un.Phone Print program"
  SectionIn RO
  Call un.WaitUntilClosed
  SetShellVarContext current
  ; If "away from home" is on, take the forwarded port off the router. Silent,
  ; and it gives up by itself when the router does not answer.
  IfFileExists "$INSTDIR\${EXE}" 0 +2
    ExecWait '"$INSTDIR\${EXE}" --remove-forwarding'
  ; The helper's "Start Phone Print when I sign in" shortcut, if ticked.
  Delete "$SMSTARTUP\${NAME}.lnk"
  Delete "$SMPROGRAMS\${NAME}.lnk"
  ; Only delete the folder tree where the program really is.
  IfFileExists "$INSTDIR\${EXE}" 0 +2
    RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\${EXE}"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\NOTICE.md"
  Delete "$INSTDIR\THIRD_PARTY_NOTICES.txt"
  Delete "$INSTDIR\Uninstall.exe"
  SetOutPath "$TEMP"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNKEY}"
SectionEnd

Section /o "un.Delete my settings and saved files"
  SetShellVarContext current
  RMDir /r "$LOCALAPPDATA\PhonePrint"
SectionEnd
