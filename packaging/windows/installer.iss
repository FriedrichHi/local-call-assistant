; The Windows installer of Local Call Assistant, for Inno Setup 6.7.
;
; Built by Build-Installer.ps1, which gathers the files and passes AppName, AppId,
; Publisher, MaintenanceMutex, PlainVersion, WindowsVersion, PythonVersion, Stage,
; Megabytes, PartsMegabytes, SmallestModel and LargestModel.
; For the installers that Test-Installer.ps1 uses to see an update fail, also Variant
; with FailsHalfway or with another Manifest. Those are never given out.
;
; It only puts the program there, for the current user and without administrator rights.
; The guided setup is the program's own first start, because an installer that comes
; through winget runs without showing anything. The speech parts are not in here: the
; first start downloads them after a yes.
;
; Its pages and words follow the installer of Voice Broker (packaging/windows there),
; so that both programs are installed the same way.

#ifndef Manifest
  #define Manifest "files.txt"
#endif

[Setup]
; Windows and winget know the program by this. It never changes.
AppId={{{#AppId}}
AppName={#AppName}
AppVersion={#WindowsVersion}
AppVerName={#AppName} {#PlainVersion}
VersionInfoVersion={#WindowsVersion}
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\program\call-assistant.ico
AppPublisher={#Publisher}
AppPublisherURL=https://github.com/FriedrichHi/local-call-assistant
AppSupportURL=https://github.com/FriedrichHi/local-call-assistant/issues
AppUpdatesURL=https://github.com/FriedrichHi/local-call-assistant/releases

; For this user only, never with administrator rights.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

DisableWelcomePage=no
DisableDirPage=yes
DisableProgramGroupPage=yes
; Windows' own controls, light or dark as Windows is set. Larger than usual (120), so
; that the whole summary shows without scrolling.
WizardStyle=modern dynamic
WizardSizePercent=140
SetupIconFile={#Stage}\program\call-assistant.ico

; Never let Windows close the program by itself: that could cut off a recording.
; The program is asked to end instead, and it refuses while it records (see the code
; at the end of this file).
CloseApplications=no
RestartApplications=no
SetupLogging=yes
Compression=lzma2
SolidCompression=yes
#ifdef Variant
OutputBaseFilename=LocalCallAssistant-{#PlainVersion}-Setup-{#Variant}
#else
OutputBaseFilename=LocalCallAssistant-{#PlainVersion}-Setup
#endif
; SIGNING: once there is a certificate, SignTool= belongs here, and SignedUninstaller=yes.

[Messages]
SetupWindowTitle=Install %1
UninstallAppFullTitle=Remove %1
WelcomeLabel1=Calls become transcripts, on your own computer
WelcomeLabel2={#AppName} turns a call into a transcript on this computer, and into a short summary if you want one. It records nothing until you have confirmed that everyone in the call agreed.%n%nThis only puts the program here. The first time you open it, it shows what it still needs for transcripts and asks before it downloads anything.
WizardSelectTasks=Icons
SelectTasksDesc=Where do you want to open {#AppName} from?
SelectTasksLabel2=It is always in the Start menu.
WizardReady=Summary
ClickNext=Nothing is changed until you choose Install.
ReadyLabel1=Nothing has been changed yet.
ReadyLabel2a=Choose Install to go ahead, or Back to change something.
ReadyLabel2b=Choose Install to go ahead.
WizardPreparing=Getting ready
PreparingDesc=Looking for a {#AppName} that is open.
WizardInstalling=Installing
InstallingLabel=Copying the files. Nothing is downloaded.
FinishedHeadingLabel={#AppName} is installed
FinishedLabel=You find it in the Start menu. The first time you open it, it leads you through the setup.
FinishedLabelNoIcons=You find it in the Start menu. The first time you open it, it leads you through the setup.
ClickFinish=
ConfirmUninstall=Remove %1 from this computer?%n%nIf it is open, it is closed first. A recording that is running is never cut off. Your recordings, transcripts and settings stay.
UninstallStatusLabel=Removing the program and its icons.
UninstalledAll=%1 is removed.

[Tasks]
Name: "desktopicon"; Description: "Also put an icon on the desktop"; Flags: unchecked

[Files]
; Everything the installer brings is in the one folder "program". An update moves that
; folder aside first and puts the new one in its place (see PrepareToInstall), so
; nothing old stays behind and a failed update can put the old version back whole.
; The speech parts are beside it and stay; the program checks at its start whether
; they still fit.
Source: "{#Stage}\program\*"; DestDir: "{app}\program"; Flags: recursesubdirs createallsubdirs ignoreversion
#ifdef FailsHalfway
; Only in the installer that Test-Installer.ps1 uses to see an update fail after the
; files were copied: this file is not there.
Source: "{src}\not-there.bin"; DestDir: "{app}\program"; Flags: external
#endif
; Every file above with its checksum. Not copied: the code below reads it to see that
; each file is in place as it was built, before the new version counts (Whole).
Source: "{#Stage}\{#Manifest}"; Flags: dontcopy

[Icons]
; Never over an icon of that name that is not ours, and removed by the code below only
; while it is still ours.
Name: "{userprograms}\{#AppName}"; Filename: "{app}\program\python\pythonw.exe"; Parameters: "-m local_call_assistant.desktop"; WorkingDir: "{app}"; IconFilename: "{app}\program\call-assistant.ico"; Comment: "Turns a call into a transcript on this computer"; Flags: uninsneveruninstall; Check: MayPutIcon('{userprograms}')
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\program\python\pythonw.exe"; Parameters: "-m local_call_assistant.desktop"; WorkingDir: "{app}"; IconFilename: "{app}\program\call-assistant.ico"; Comment: "Turns a call into a transcript on this computer"; Flags: uninsneveruninstall; Tasks: desktopicon; Check: MayPutIcon('{userdesktop}')

[Run]
Filename: "{app}\program\python\pythonw.exe"; Parameters: "-m local_call_assistant.desktop"; WorkingDir: "{app}"; Description: "Open {#AppName} now"; Flags: postinstall nowait skipifsilent; Check: MayOpenNow

[UninstallDelete]
; What the program made inside its own folder: the downloaded speech parts and the
; files Python writes next to the code. Recordings and settings are never here; the
; code below refuses to go on if it finds any.
Type: filesandordirs; Name: "{app}\parts"
Type: filesandordirs; Name: "{app}\parts.part"
Type: filesandordirs; Name: "{app}\parts.old"
Type: filesandordirs; Name: "{app}\cache"
Type: filesandordirs; Name: "{app}\program"
Type: filesandordirs; Name: "{app}\program.before"
Type: filesandordirs; Name: "{app}\program.old"
Type: files; Name: "{app}\update-in-progress.txt"
Type: dirifempty; Name: "{app}"

[Code]
const
  // What "pythonw -m local_call_assistant.desktop --quit" answers (desktop/starter.py).
  StillRecording = 3;
  StillWorking = 4;
  // Nothing of this installation was open, so nothing was ended.
  NotOpen = 8;
  NoAnswer = -1;
  // What this ends with when Windows went through with the installation but not every
  // file is in place. Then nothing of the new version is kept. Not one of the numbers
  // Inno Setup uses itself (0 to 8).
  NotCompleted = 20;
  // Held while this installs, updates or removes. Only one of them at a time, and
  // while it is held the program does not start (desktop/installed.py).
  MaintenanceMutex = '{#MaintenanceMutex}';
  AlreadyExists = 183;
  // How long a program that is just closing may take, in half seconds.
  ClosingTries = 20;
  Gap = #13#10#13#10;
  // For opening a file: to read and write, shared with nobody.
  OpenReadWrite = 2;
  ShareExclusive = 16;
  // The version before, moved aside whole until the new one is in place. A folder of
  // this name is always a whole version: what is being deleted is renamed first.
  Before = '.before';
  Leftover = '.old';
  // Written into a program folder after every file in it was checked. With it the
  // folder says itself that it is a whole version, and whose.
  Complete = '\installation.txt';
  NoMark = 0;
  GoodMark = 1;
  UnclearMark = 2;
  // The installer's own note beside the program folder, of what it has begun and not
  // finished. Its first line is the AppId; then one word for each thing. Without the
  // word, a folder is not taken for the installer's, whatever its name.
  Unfinished = '\update-in-progress.txt';
  // "program" without the file above is what this installer was copying.
  Filling = 'filling';
  // "program.old" is what this installer moved there to delete it.
  Waste = 'waste';
  // What to do about what an earlier installation left behind (Plan).
  GoOn = 0;
  ClearAside = 1;
  PutAsideBack = 2;
  UndoHalf = 3;
  ClearHalf = 4;
  NotClear = 5;
  // How long the program may take to answer when asked to end, in half seconds.
  AnswerTries = 180;
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{' + '{#AppId}' + '}_is1';

var
  Guard: THandle;
  Began, Moved, Finished, Failed, WasOpen, OpenedAgain: Boolean;
  // How Windows listed the program before this began (Remember).
  WasListed, HadVersion, HadNumbers: Boolean;
  OldVersion: String;
  OldMajor, OldMinor: Cardinal;

function CreateMutexW(Attributes: THandle; InitialOwner: Integer; Name: String): THandle;
  external 'CreateMutexW@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Integer;
  external 'CloseHandle@kernel32.dll stdcall';

function ProgramDir(): String;
begin
  Result := ExpandConstant('{app}\program');
end;

function DataFolder(): String;
begin
  // Where recordings, transcripts and settings are (config.py). Never the program folder.
  Result := GetEnv('LCA_HOME');
  if Result = '' then
    Result := ExpandConstant('{localappdata}\local-call-assistant');
end;

function Hold(): Boolean;
var
  Error: Integer;
begin
  // True if this is the only installer, update or removal at work from now on.
  Result := True;
  if Guard <> 0 then
    Exit;
  Guard := CreateMutexW(0, 0, MaintenanceMutex);
  Error := DLLGetLastError();
  if (Guard <> 0) and (Error = AlreadyExists) then
  begin
    CloseHandle(Guard);
    Guard := 0;
  end;
  Result := (Guard <> 0);
end;

procedure LetGo();
begin
  if Guard <> 0 then
  begin
    CloseHandle(Guard);
    Guard := 0;
  end;
end;

function IsEmpty(Dir: String): Boolean;
var
  Found: TFindRec;
begin
  // Also true when there is no such folder. A folder that cannot be read is not empty.
  Result := True;
  if not DirExists(Dir) then
    Exit;
  if not FindFirst(Dir + '\*', Found) then
  begin
    Result := False;
    Exit;
  end;
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') then
        Result := False;
    until (not Result) or (not FindNext(Found));
  finally
    FindClose(Found);
  end;
end;

function NamesAVersion(Line: String): Boolean;
var
  Tail: String;
  I: Integer;
begin
  // The name of the program and a version behind it, nothing else.
  Result := False;
  if Pos('{#AppName} ', Line) <> 1 then
    Exit;
  Tail := Copy(Line, Length('{#AppName} ') + 1, Length(Line));
  if (Tail = '') or (Length(Tail) > 40) then
    Exit;
  for I := 1 to Length(Tail) do
    if Pos(Copy(Tail, I, 1), '0123456789abcdefghijklmnopqrstuvwxyz.+-') = 0 then
      Exit;
  Result := True;
end;

function Mark(Dir: String): Integer;
var
  Lines: TArrayOfString;
begin
  // What a program folder says about itself. No file and a file that cannot be read
  // are two things: only a folder without the file is taken for one that was cut off.
  Result := NoMark;
  if DirExists(Dir + Complete) then
    Result := UnclearMark
  else if FileExists(Dir + Complete) then
  begin
    Result := UnclearMark;
    if LoadStringsFromFile(Dir + Complete, Lines) and (GetArrayLength(Lines) = 2) and (Lines[0] = '{#AppId}') and NamesAVersion(Lines[1]) then
      Result := GoodMark;
  end;
end;

function NoteIsOurs(var Lines: TArrayOfString): Boolean;
var
  I: Integer;
begin
  // The file is there and is this installer's note: the AppId, then words it knows.
  Result := LoadStringsFromFile(ExpandConstant('{app}') + Unfinished, Lines) and (GetArrayLength(Lines) >= 1) and (Lines[0] = '{#AppId}');
  if Result then
    for I := 1 to GetArrayLength(Lines) - 1 do
      if (Lines[I] <> Filling) and (Lines[I] <> Waste) then
        Result := False;
end;

function NoteInTheWay(): Boolean;
var
  Lines: TArrayOfString;
begin
  // Something has the name of the note and is not the note. It is never written over.
  Result := DirExists(ExpandConstant('{app}') + Unfinished)
    or (FileExists(ExpandConstant('{app}') + Unfinished) and (not NoteIsOurs(Lines)));
end;

function Noted(Which: String): Boolean;
var
  Lines: TArrayOfString;
  I: Integer;
begin
  Result := False;
  if NoteIsOurs(Lines) then
    for I := 1 to GetArrayLength(Lines) - 1 do
      if Lines[I] = Which then
        Result := True;
end;

function Note(Which: String; Add: Boolean): Boolean;
var
  Lines: TArrayOfString;
  Words: String;
  I: Integer;
begin
  // Puts a word into the note or takes it out, and reads it back. A note without words
  // goes. False if that did not work; then nothing may rely on it.
  Result := False;
  if NoteInTheWay() then
    Exit;
  Words := '';
  if NoteIsOurs(Lines) then
    for I := 1 to GetArrayLength(Lines) - 1 do
      if Lines[I] <> Which then
        Words := Words + Lines[I] + #13#10;
  if Add then
    Words := Words + Which + #13#10;
  if Words = '' then
    Result := (not FileExists(ExpandConstant('{app}') + Unfinished)) or DeleteFile(ExpandConstant('{app}') + Unfinished)
  else
    Result := ForceDirectories(ExpandConstant('{app}'))
      and SaveStringToFile(ExpandConstant('{app}') + Unfinished, '{#AppId}' + #13#10 + Words, False)
      and (Noted(Which) = Add);
end;

function SaysItIsOurs(): Boolean;
begin
  // Windows does not list the program (a failed update can lose that line), so the
  // folder has to say it itself: a whole version, here or moved aside, or the note of
  // an installation that began here.
  Result := (Mark(ProgramDir()) = GoodMark) or (Mark(ProgramDir() + Before) = GoodMark) or Noted(Filling);
end;

function StartsAtAll(Dir: String): Boolean;
begin
  // The files without which nothing of a version starts. A mark can outlive them.
  Result := FileExists(Dir + '\python\pythonw.exe') and FileExists(Dir + '\python\python.exe')
    and FileExists(Dir + '\app\local_call_assistant\__init__.py');
end;

function Whole(): Boolean;
var
  Lines: TArrayOfString;
  I: Integer;
  Path: String;
begin
  // Whether every file of this installer is in place as it was built. Windows offers to
  // skip a file it cannot copy; a version with such a gap must never count.
  Result := False;
  try
    ExtractTemporaryFile('{#Manifest}');
    if (not LoadStringsFromFile(ExpandConstant('{tmp}\{#Manifest}'), Lines)) or (GetArrayLength(Lines) = 0) then
    begin
      Log('The list of files could not be read.');
      Exit;
    end;
    for I := 0 to GetArrayLength(Lines) - 1 do
    begin
      // 64 figures of the checksum, a space, the path below the program folder.
      Path := ProgramDir() + '\' + Copy(Lines[I], 66, Length(Lines[I]));
      if (Length(Lines[I]) < 66) or (not FileExists(Path)) or (CompareText(GetSHA256OfFile(Path), Copy(Lines[I], 1, 64)) <> 0) then
      begin
        Log('Not in place as it was built: ' + Path);
        Exit;
      end;
    end;
    Result := True;
  except
    Log('The files could not be checked: ' + GetExceptionMessage);
  end;
end;

function WriteMark(): Boolean;
begin
  Result := SaveStringToFile(ProgramDir() + Complete, '{#AppId}' + #13#10 + '{#AppName} {#PlainVersion}' + #13#10, False)
    and (Mark(ProgramDir()) = GoodMark);
end;

function Inside(Path: String): Boolean;
begin
  // Whether a place the settings name lies in the program folder.
  Result := (Path <> '') and (Pos(Lowercase(AddBackslash(ExpandConstant('{app}'))), Lowercase(AddBackslash(ExpandFileName(Path)))) = 1);
end;

function AskToEnd(): Integer;
var
  Python, Answer: String;
  Text: AnsiString;
  Code, Tries: Integer;
begin
  // Ask the program of this installation to end. It refuses while it records. 0: it was
  // open and has ended. NotOpen: it was not open, or what is open was started from
  // somewhere else and is left alone. Any other answer is not trusted; then only the
  // look at the files counts (StillOpen). The answer comes in a file, so that this never
  // waits longer than AnswerTries for a program that hangs.
  // -B: Python writes nothing into the program folder while it answers.
  Result := NotOpen;
  Python := ProgramDir() + '\python\pythonw.exe';
  if not FileExists(Python) then
    Exit;
  Answer := ExpandConstant('{tmp}\answer.txt');
  DeleteFile(Answer);
  Result := NoAnswer;
  if Exec(Python, '-B -m local_call_assistant.desktop --quit --answer "' + Answer + '"', ExpandConstant('{app}'), SW_HIDE, ewNoWait, Code) then
    for Tries := 1 to AnswerTries do
    begin
      if LoadStringFromFile(Answer, Text) and (Trim(String(Text)) <> '') then
      begin
        Result := StrToIntDef(Trim(String(Text)), NoAnswer);
        Break;
      end;
      Sleep(500);
    end;
  Log('Asked the program to end. Its answer: ' + IntToStr(Result));
end;

function InUse(Path: String): Boolean;
var
  Stream: TFileStream;
begin
  // A program file that runs cannot be opened for writing.
  Result := False;
  if not FileExists(Path) then
    Exit;
  try
    Stream := TFileStream.Create(Path, OpenReadWrite or ShareExclusive);
    Stream.Free;
  except
    Result := True;
  end;
end;

function Running(): Boolean;
begin
  // Whether anything of this installation runs right now, whatever it answered before.
  Result := InUse(ProgramDir() + '\python\pythonw.exe') or InUse(ProgramDir() + '\python\python.exe') or InUse(ProgramDir() + '\uv\uv.exe');
end;

function StillOpen(): Boolean;
var
  Tries: Integer;
begin
  // The same, with a little time for a program that is just closing.
  Result := True;
  for Tries := 1 to ClosingTries do
  begin
    if not Running() then
    begin
      Result := False;
      Exit;
    end;
    Sleep(500);
  end;
end;

function IsDataFolder(Dir: String): Boolean;
var
  Signs: Integer;
begin
  // The folder with recordings has these side by side (storage/spool.py, config.py).
  // Two of them are enough: one that was copied back may be incomplete.
  Signs := 0;
  if DirExists(Dir + '\recordings') then Signs := Signs + 1;
  if DirExists(Dir + '\manifests') then Signs := Signs + 1;
  if DirExists(Dir + '\locks') then Signs := Signs + 1;
  if DirExists(Dir + '\consent') then Signs := Signs + 1;
  if FileExists(Dir + '\config.toml') then Signs := Signs + 1;
  Result := (Signs >= 2);
end;

function DataFolderIn(Dir: String): String;
var
  Found: TFindRec;
begin
  // The folder with recordings somewhere inside Dir, or nothing. It goes by what is in
  // a folder, not by its name or by what the settings say today. A folder that cannot
  // be looked into counts too: nothing is removed that was not seen.
  Result := '';
  if not DirExists(Dir) then
    Exit;
  if IsDataFolder(Dir) then
  begin
    Result := Dir;
    Exit;
  end;
  if not FindFirst(Dir + '\*', Found) then
  begin
    Result := Dir;
    Exit;
  end;
  try
    repeat
      if ((Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) and (Found.Name <> '.') and (Found.Name <> '..') then
        Result := DataFolderIn(Dir + '\' + Found.Name);
    until (Result <> '') or (not FindNext(Found));
  finally
    FindClose(Found);
  end;
end;

function Cleared(): Boolean;
begin
  // What an earlier update could not delete has to go first, so that its name is free.
  // Only what the note says is the installer's waste; that may go piece by piece.
  Result := not DirExists(ProgramDir() + Leftover);
  if (not Result) and Noted(Waste) then
  begin
    DelTree(ProgramDir() + Leftover, True, True, True);
    Result := not DirExists(ProgramDir() + Leftover);
  end;
  if Result and Noted(Waste) then
    Note(Waste, False);
end;

function Retire(Dir: String): Boolean;
begin
  // Out of the way in one step, under the name for waste, and then deleted. So a folder
  // that is half deleted never has the name of a version. Noted first: what cannot be
  // deleted right now goes with the next update (Cleared), and only because of the note.
  Result := Cleared() and Note(Waste, True) and RenameFile(Dir, ProgramDir() + Leftover);
  if Result then
    Cleared()
  else if not DirExists(ProgramDir() + Leftover) then
    Note(Waste, False);
end;

function Plan(): Integer;
var
  Here, Aside: Integer;
  IsHere: Boolean;
begin
  // What an earlier installation left, and what to do about it. This only looks. Only a
  // few cases are clear enough to act on; in every other one nothing is touched.
  IsHere := DirExists(ProgramDir());
  Here := Mark(ProgramDir());
  Aside := Mark(ProgramDir() + Before);
  Result := NotClear;
  if NoteInTheWay() or (DirExists(ProgramDir() + Leftover) and (not Noted(Waste))) then
    // Something with one of the installer's names that the installer did not make.
    Result := NotClear
  else if not DirExists(ProgramDir() + Before) then
  begin
    if (not IsHere) or (Here = GoodMark) then
      // Nothing, or a version that says it is whole: the usual case.
      Result := GoOn
    else if (Here = NoMark) and Noted(Filling) and (not Running()) then
      // A first installation was cut off. What it began is not run; it goes.
      Result := ClearHalf;
  end
  else if Aside = GoodMark then
  begin
    if (Here = GoodMark) and StartsAtAll(ProgramDir()) then
      // That update went through; only the version before was not cleared away. Not if
      // the version here lost its files since: then the one aside may be the last
      // that works, and both stay.
      Result := ClearAside
    else if not IsHere then
      // That update was cut off before it copied anything.
      Result := PutAsideBack
    else if (Here = NoMark) and Noted(Filling) and (not Running()) then
      // That update was cut off in the middle. The version before is whole; what the
      // installer began in its place goes, and the whole one comes back.
      Result := UndoHalf;
  end;
  Log('What an earlier installation left. Here: ' + IntToStr(Here) + ', aside: ' + IntToStr(Aside) + ', filling: ' + IntToStr(Ord(Noted(Filling))) + ', waste: ' + IntToStr(Ord(Noted(Waste))) + ', to do: ' + IntToStr(Result));
end;

function PutInOrder(What: Integer): Boolean;
begin
  Result := True;
  if What = ClearAside then
    Result := Retire(ProgramDir() + Before)
  else if What = PutAsideBack then
    Result := RenameFile(ProgramDir() + Before, ProgramDir())
  else if What = UndoHalf then
    Result := Retire(ProgramDir()) and RenameFile(ProgramDir() + Before, ProgramDir())
  else if What = ClearHalf then
    Result := Retire(ProgramDir());
end;

procedure OpenAgain();
var
  Code: Integer;
begin
  // The program was open and this closed it: it is opened again, also when nothing came
  // of the installation. Only a whole version is ever started. It does not start while
  // the lock is held, so that goes first.
  if (not WasOpen) or OpenedAgain or (Mark(ProgramDir()) <> GoodMark) then
    Exit;
  WasOpen := False;
  if Guard <> 0 then
  begin
    CloseHandle(Guard);
    Guard := 0;
  end;
  OpenedAgain := Exec(ProgramDir() + '\python\pythonw.exe', '-m local_call_assistant.desktop', ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, Code);
end;

function WhyNotNow(Again: String; Installing: Boolean): String;
var
  Code, What: Integer;
  Kept, Place: String;
begin
  // Empty: the program is closed and stays closed, and nothing of the user's is in the
  // way. Otherwise the text says what happened, what stayed as it was and what to do.
  // Everything is looked at first; nothing is changed or closed before all of it is clear.
  Result := '';
  WasOpen := False;
  OpenedAgain := False;
  if not Hold() then
  begin
    Result := 'Another installation, update or removal of {#AppName} is running.' + Gap + 'Nothing was changed.' + Gap + 'Wait until it is finished, then ' + Again + '.';
    Exit;
  end;
  // First of all: is this folder ours? Nothing in a folder of somebody else is run,
  // moved or deleted, and the program is installed in one folder only.
  if Installing then
  begin
    if RegKeyExists(HKA, UninstallKey) then
    begin
      Place := '';
      if (not RegQueryStringValue(HKA, UninstallKey, 'Inno Setup: App Path', Place)) or (Place = '') then
        Result := 'Windows lists {#AppName} as installed, but not in which folder.' + Gap + 'Nothing was changed.' + Gap + 'Remove {#AppName} in Windows'' settings (Apps, Installed apps), then ' + Again + '. Your recordings stay.'
      else if CompareText(RemoveBackslashUnlessRoot(Place), RemoveBackslashUnlessRoot(ExpandConstant('{app}'))) <> 0 then
        Result := '{#AppName} is already installed in another folder:' + #13#10 + Place + Gap + 'Nothing was changed.' + Gap + 'Remove it first in Windows'' settings (Apps, Installed apps), then ' + Again + '. Your recordings stay.';
    end
    else if (not IsEmpty(ExpandConstant('{app}'))) and (not SaysItIsOurs()) then
      Result := 'This folder has other things in it:' + #13#10 + ExpandConstant('{app}') + Gap + 'Nothing was changed.' + Gap + 'Move or delete that folder, then ' + Again + '.';
  end;
  if Result = '' then
  begin
    Kept := DataFolderIn(ExpandConstant('{app}'));
    if (Kept = '') and Inside(GetEnv('LCA_HOME')) then
      Kept := GetEnv('LCA_HOME');
    if (Kept = '') and Inside(GetEnv('LCA_CONFIG')) then
      Kept := GetEnv('LCA_CONFIG');
    if Kept <> '' then
      Result := 'Recordings or settings are kept inside the program folder, or a folder there cannot be read:' + #13#10 + Kept + Gap + 'Nothing was changed.' + Gap + 'Move them to another place, then ' + Again + '.';
  end;
  // What an earlier installation left: whether it can be put in order is decided before
  // anything is closed or deleted. Removing asks the same, because it deletes by name.
  What := GoOn;
  if Result = '' then
  begin
    What := Plan();
    if (What = NotClear) and Installing then
      Result := 'An earlier installation was cut off, or something is in the program folder that this installer did not put there:' + #13#10 + ExpandConstant('{app}') + Gap + 'Nothing was changed.' + Gap + 'Look into that folder and move away what you want to keep. Then delete that folder and ' + Again + '. Your recordings are not in that folder; they stay.'
    else if What = NotClear then
      Result := 'An earlier installation was cut off, or something is in the program folder that the installer did not put there:' + #13#10 + ExpandConstant('{app}') + Gap + 'Nothing was changed.' + Gap + 'Look into that folder and move away what you want to keep. Then delete that folder yourself; Windows offers to take the program off its list the next time you remove it. Your recordings are not in that folder; they stay.';
  end;
  if (Result = '') and Running() then
  begin
    // Something of this installation runs. Only then, and only a whole version, is
    // asked to end; a program started from somewhere else is not this one's business.
    Code := NotOpen;
    if Mark(ProgramDir()) = GoodMark then
      Code := AskToEnd();
    // Only a program that this closed is opened again afterwards.
    WasOpen := (Code = 0);
    // Whatever it answered, the look at the files follows.
    if Code = StillRecording then
      Result := 'A recording is running.' + Gap + 'Nothing was changed, and the recording goes on.' + Gap + 'Stop and save the recording in {#AppName}, then ' + Again + '.'
    else if Code = StillWorking then
      Result := '{#AppName} is at work: it writes a transcript or a summary, or it downloads its speech parts.' + Gap + 'Nothing was changed, and the work goes on.' + Gap + 'Wait until it is done, then ' + Again + '.'
    else if StillOpen() then
      Result := '{#AppName} is still open, or it does not answer.' + Gap + 'Nothing was changed.' + Gap + 'Close its window, then ' + Again + '. If no window is open, restart the computer first.';
  end;
  if (Result = '') and Installing then
  begin
    // Only now, with everything closed, is anything deleted or moved. The name for
    // waste has to be free afterwards: the installation needs it to undo itself.
    if not Cleared() then
      Result := 'Files that an earlier update left over cannot be removed right now.' + Gap + 'The program and your recordings were not changed.' + Gap + 'Restart the computer, then ' + Again + '.'
    else if (not PutInOrder(What)) or DirExists(ProgramDir() + Leftover) then
      Result := 'What an earlier installation left behind cannot be put in order right now.' + Gap + 'Your recordings were not changed.' + Gap + 'Restart the computer, then ' + Again + '.';
  end;
  if Result <> '' then
  begin
    OpenAgain();
    LetGo();
  end;
end;

procedure Remember();
begin
  // How Windows lists the program now, to put that back if this installation fails
  // after Windows has taken it for done.
  WasListed := RegKeyExists(HKA, UninstallKey);
  HadVersion := RegQueryStringValue(HKA, UninstallKey, 'DisplayVersion', OldVersion);
  HadNumbers := RegQueryDWordValue(HKA, UninstallKey, 'MajorVersion', OldMajor) and RegQueryDWordValue(HKA, UninstallKey, 'MinorVersion', OldMinor);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  // A text here stops the installation before anything is changed.
  Result := WhyNotNow('start this installer again', True);
  if Result <> '' then
    Exit;
  Moved := False;
  Remember();
  // Noted first, so that whatever is cut off from here on can be told from other things.
  Began := Note(Filling, True);
  if not Began then
    Result := 'Nothing can be written into the program folder:' + #13#10 + ExpandConstant('{app}') + Gap + 'Nothing was changed.' + Gap + 'Restart the computer, then start this installer again.'
  else if DirExists(ProgramDir()) then
  begin
    // The present version is moved aside, not deleted, until the new one is in place.
    Moved := RenameFile(ProgramDir(), ProgramDir() + Before);
    if not Moved then
    begin
      Began := False;
      Note(Filling, False);
      Result := 'The version that is installed now could not be moved aside.' + Gap + 'Nothing was changed.' + Gap + 'Restart the computer, then start this installer again.';
    end;
  end;
  if Result <> '' then
  begin
    OpenAgain();
    LetGo();
  end;
end;

procedure PutBack();
begin
  // The installation did not get through: what it began goes out of the way, and the
  // version that was there comes back. Only after this installer began to change things.
  if not Began then
    Exit;
  if DirExists(ProgramDir()) and (not Retire(ProgramDir())) then
  begin
    // It stays, without saying that it is whole, next to the note. The next
    // installation clears it and puts the version before back.
    DeleteFile(ProgramDir() + Complete);
    Log('What this installation began could not be moved out of the way. The next installation does it.');
    Exit;
  end;
  if Moved then
  begin
    if RenameFile(ProgramDir() + Before, ProgramDir()) then
      Moved := False
    else
      Log('The version before stays in ' + ProgramDir() + Before + ': it could not be moved back. The next installation puts it back.');
  end;
  if not Moved then
  begin
    Note(Filling, False);
    // After a first installation that Windows undid, the folder is empty and goes too.
    RemoveDir(ExpandConstant('{app}'));
  end;
  Began := False;
end;

procedure ListAsBefore();
var
  Code: Integer;
begin
  // Windows has taken the installation for done: it lists the new version, and the
  // removal and the icons are in place. Nothing undoes that by itself any more.
  if Mark(ProgramDir()) = GoodMark then
  begin
    // The version before is back, so Windows lists that one again. The removal that
    // is there now removes the version before just as well: it deletes whole folders.
    if HadVersion then
      RegWriteStringValue(HKA, UninstallKey, 'DisplayVersion', OldVersion);
    if HadNumbers then
    begin
      RegWriteDWordValue(HKA, UninstallKey, 'MajorVersion', OldMajor);
      RegWriteDWordValue(HKA, UninstallKey, 'MinorVersion', OldMinor);
      RegWriteDWordValue(HKA, UninstallKey, 'VersionMajor', OldMajor);
      RegWriteDWordValue(HKA, UninstallKey, 'VersionMinor', OldMinor);
    end;
  end
  else if (not WasListed) and (not DirExists(ProgramDir() + Before)) and (not DirExists(ExpandConstant('{app}\parts'))) then
  begin
    // A first installation: nothing of it stays, not in the Windows app list and no
    // icon. The removal that was just put there does that; it needs the lock.
    LetGo();
    if not Exec(ExpandConstant('{uninstallexe}'), '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Log('What was installed could not be removed again. Remove {#AppName} in Windows'' settings.');
  end;
end;

procedure Discard();
begin
  // The new version is in place; the one that was moved aside can go.
  if not Moved then
    Exit;
  if Retire(ProgramDir() + Before) then
    Moved := False
  else
    Log('The version before stays in ' + ProgramDir() + Before + '. The new version says that it is whole, so the next update clears it away.');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    if Whole() and WriteMark() then
    begin
      // Every file is in place as it was built, and the folder says so: from here on
      // the new version counts.
      Finished := True;
      Discard();
      Note(Filling, False);
    end
    else
    begin
      // Windows went through with it, so nothing is undone by itself any more.
      Failed := True;
      Log('Not every file is in place. Nothing of the new version is kept.');
      PutBack();
      ListAsBefore();
    end;
    // From here on the program may start again. It was open before, so it is opened again.
    LetGo();
    OpenAgain();
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and Failed then
  begin
    WizardForm.FinishedHeadingLabel.Caption := '{#AppName} was not installed';
    if Mark(ProgramDir()) = GoodMark then
      WizardForm.FinishedLabel.Caption := 'Not every file could be copied. The version you had before is back and works as it did. Your recordings and settings were not changed.' + Gap + 'Start this installer again. If it happens again, restart the computer first.'
    else
      WizardForm.FinishedLabel.Caption := 'Not every file could be copied, so nothing was kept. Your recordings and settings were not changed.' + Gap + 'Start this installer again. If it happens again, restart the computer first.';
    // The labels have the size of the words they had before.
    WizardForm.FinishedHeadingLabel.AdjustHeight;
    WizardForm.FinishedLabel.Top := WizardForm.FinishedHeadingLabel.Top + WizardForm.FinishedHeadingLabel.Height + ScaleY(12);
    WizardForm.FinishedLabel.AdjustHeight;
  end;
end;

function GetCustomSetupExitCode(): Integer;
begin
  // Also without a window, whoever started this learns that nothing was installed.
  Result := 0;
  if Failed then
    Result := NotCompleted;
end;

procedure DeinitializeSetup();
begin
  if (not Finished) and (not Failed) then
    PutBack();
  // Back as it was: then also open, if it was. Never next to something half done.
  OpenAgain();
  LetGo();
end;

function ModelsFolder(): String;
var
  Found: TFindRec;
  Any: Boolean;
begin
  // Where speech models are kept for all programs that use them (settings.py), if any
  // of this program's kind is there.
  Result := GetEnv('HF_HUB_CACHE');
  if Result = '' then
  begin
    Result := GetEnv('HF_HOME');
    if Result = '' then
      Result := ExpandConstant('{%USERPROFILE}\.cache\huggingface');
    Result := Result + '\hub';
  end;
  Any := False;
  if FindFirst(Result + '\models--Systran--faster-whisper-*', Found) then
  begin
    try
      repeat
        if (Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
          Any := True;
      until Any or (not FindNext(Found));
    finally
      FindClose(Found);
    end;
  end;
  if not Any then
    Result := '';
end;

function MayOpenNow(): Boolean;
begin
  // The tick box on the last page: not when it was opened again already, and never
  // when nothing was installed.
  Result := (not OpenedAgain) and (not Failed);
end;

function IconFile(Folder: String): String;
begin
  Result := ExpandConstant(Folder) + '\{#AppName}.lnk';
end;

function OwnIcon(Icon: String): Boolean;
var
  Shell, Link: Variant;
  Target: String;
begin
  // Whether the icon opens something in this program's folder.
  Result := False;
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(Icon);
    Target := Link.TargetPath;
    Result := (Pos(Lowercase(ExpandConstant('{app}\')), Lowercase(Target)) = 1);
  except
    Log('Could not read the icon ' + Icon + ': ' + GetExceptionMessage);
  end;
end;

function MayPutIcon(Folder: String): Boolean;
var
  Base: String;
begin
  // Nothing of that name yet, or an icon of ours. Windows has other kinds of icon with
  // the same name, and writing ours would delete them, so they are a reason not to.
  Base := ExpandConstant(Folder) + '\{#AppName}';
  Result := not (FileExists(Base + '.url') or FileExists(Base + '.pif') or DirExists(Base) or DirExists(Base + '.lnk'));
  if Result and FileExists(Base + '.lnk') then
    Result := OwnIcon(Base + '.lnk');
end;

procedure RemoveOwnIcon(Folder: String);
begin
  if FileExists(IconFile(Folder)) and OwnIcon(IconFile(Folder)) then
    DeleteFile(IconFile(Folder));
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  Icons, Existing: String;
begin
  Icons := 'Start menu';
  if WizardIsTaskSelected('desktopicon') then
    Icons := 'Start menu and desktop';
  Existing := '';
  if FileExists(ProgramDir() + '\python\python.exe') then
    Existing := NewLine + NewLine + 'There is already a version here' + NewLine +
      Space + 'It is replaced. Your recordings, transcripts and settings stay.' + NewLine +
      Space + 'If it is open, it closes now and opens again afterwards.' + NewLine +
      Space + 'While it records a call or is at work on one, nothing is changed.';
  Result :=
    'What' + NewLine +
    Space + '{#AppName} {#PlainVersion}, with its own Python {#PythonVersion}' + NewLine +
    Space + 'A Python you already have is not used and not changed.' + NewLine + NewLine +
    'Where' + NewLine +
    Space + ExpandConstant('{app}') + NewLine +
    Space + 'About {#Megabytes} MB, only for your user' + NewLine +
    Space + 'Recordings and settings are kept apart from it, in' + NewLine +
    Space + DataFolder() + NewLine + NewLine +
    'Icons' + NewLine +
    Space + Icons + NewLine + NewLine +
    'Starts by itself' + NewLine +
    Space + 'No. It runs only while you have it open.' + NewLine + NewLine +
    'Goes online' + NewLine +
    Space + 'Not now. The first time you open it, it asks before it downloads' + NewLine +
    Space + 'what transcripts need: speech parts ({#PartsMegabytes} MB) and a speech model' + NewLine +
    Space + '({#SmallestModel} to {#LargestModel} MB, your choice).' + NewLine + NewLine +
    'Removing it' + NewLine +
    Space + 'Windows'' settings, Apps, Installed apps' + NewLine +
    Space + 'Your recordings stay. Removing the program never deletes them.' + Existing;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Why: String;
  Code: Integer;
begin
  // Asked after the person has said yes and right before anything is removed, so that
  // no recording can begin in between.
  if CurUninstallStep = usAppMutexCheck then
  begin
    Why := WhyNotNow('remove it again', False);
    if Why <> '' then
    begin
      if not UninstallSilent then
        SuppressibleMsgBox(Why, mbError, MB_OK, IDOK);
      Abort;
    end;
  end;
  if CurUninstallStep = usUninstall then
  begin
    // Only icons that are still ours.
    RemoveOwnIcon('{userprograms}');
    RemoveOwnIcon('{userdesktop}');
  end;
  // Removing never deletes recordings. Say where they are, and what else stays.
  if CurUninstallStep = usDone then
  begin
    LetGo();
    if not UninstallSilent then
    begin
      Why := '';
      if DirExists(DataFolder()) then
        Why := 'Your recordings, transcripts and settings are still here:' + Gap + DataFolder() + Gap + 'Keep the folder if you want to install {#AppName} again. Otherwise delete it yourself.';
      if ModelsFolder() <> '' then
      begin
        if Why <> '' then
          Why := Why + Gap;
        Why := Why + 'Speech models stay, because other programs can use them. If you want the space back, delete the folders that begin with models--Systran--faster-whisper here:' + Gap + ModelsFolder();
      end;
      if DirExists(DataFolder()) then
      begin
        if MsgBox(Why + Gap + 'Open the folder with your recordings now?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
          ShellExec('open', DataFolder(), '', '', SW_SHOW, ewNoWait, Code);
      end
      else if Why <> '' then
        MsgBox(Why, mbInformation, MB_OK);
    end;
  end;
end;
