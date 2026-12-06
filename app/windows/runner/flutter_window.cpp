#include "flutter_window.h"

#include <optional>
#include <filesystem>
#include <shobjidl.h>
#include <wrl/client.h>
#include <flutter/standard_method_codec.h>

#include "flutter/generated_plugin_registrant.h"

namespace {
void SaveOriginal(HWND owner, const flutter::MethodCall<flutter::EncodableValue>& call,
                  std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result) {
  if (call.method_name() != "save") {
    result->NotImplemented();
    return;
  }
  const auto* args = std::get_if<flutter::EncodableMap>(call.arguments());
  if (!args || args->count(flutter::EncodableValue("path")) == 0 ||
      args->count(flutter::EncodableValue("name")) == 0) {
    result->Error("save", "Missing download path or filename");
    return;
  }
  const auto* path = std::get_if<std::string>(&args->at(flutter::EncodableValue("path")));
  const auto* name = std::get_if<std::string>(&args->at(flutter::EncodableValue("name")));
  if (!path || !name) {
    result->Error("save", "Invalid download path or filename");
    return;
  }
  Microsoft::WRL::ComPtr<IFileSaveDialog> dialog;
  HRESULT status = CoCreateInstance(CLSID_FileSaveDialog, nullptr, CLSCTX_INPROC_SERVER,
                                    IID_PPV_ARGS(&dialog));
  if (SUCCEEDED(status)) {
    status = dialog->SetOptions(FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST | FOS_OVERWRITEPROMPT);
  }
  if (SUCCEEDED(status)) status = dialog->SetTitle(L"Save original image");
  if (SUCCEEDED(status)) status = dialog->SetFileName(std::filesystem::u8path(*name).c_str());
  if (SUCCEEDED(status)) status = dialog->Show(owner);
  if (status == HRESULT_FROM_WIN32(ERROR_CANCELLED)) {
    result->Success(flutter::EncodableValue(false));
    return;
  }
  Microsoft::WRL::ComPtr<IShellItem> destination;
  if (SUCCEEDED(status)) status = dialog->GetResult(&destination);
  PWSTR filename = nullptr;
  if (SUCCEEDED(status)) status = destination->GetDisplayName(SIGDN_FILESYSPATH, &filename);
  if (SUCCEEDED(status) && !CopyFileW(std::filesystem::u8path(*path).c_str(), filename, FALSE)) {
    status = HRESULT_FROM_WIN32(GetLastError());
  }
  CoTaskMemFree(filename);
  if (FAILED(status)) {
    result->Error("save", "Could not save image");
  } else {
    result->Success(flutter::EncodableValue(true));
  }
}
}  // namespace

FlutterWindow::FlutterWindow(const flutter::DartProject& project)
    : project_(project) {}

FlutterWindow::~FlutterWindow() {}

bool FlutterWindow::OnCreate() {
  if (!Win32Window::OnCreate()) {
    return false;
  }

  RECT frame = GetClientArea();

  // The size here must match the window dimensions to avoid unnecessary surface
  // creation / destruction in the startup path.
  flutter_controller_ = std::make_unique<flutter::FlutterViewController>(
      frame.right - frame.left, frame.bottom - frame.top, project_);
  // Ensure that basic setup of the controller was successful.
  if (!flutter_controller_->engine() || !flutter_controller_->view()) {
    return false;
  }
  RegisterPlugins(flutter_controller_->engine());
  downloads_ = std::make_unique<flutter::MethodChannel<flutter::EncodableValue>>(
      flutter_controller_->engine()->messenger(), "human_attention/downloads",
      &flutter::StandardMethodCodec::GetInstance());
  downloads_->SetMethodCallHandler([this](const auto& call, auto result) {
    SaveOriginal(GetHandle(), call, std::move(result));
  });
  SetChildContent(flutter_controller_->view()->GetNativeWindow());

  flutter_controller_->engine()->SetNextFrameCallback([&]() {
    this->Show();
  });

  // Flutter can complete the first frame before the "show window" callback is
  // registered. The following call ensures a frame is pending to ensure the
  // window is shown. It is a no-op if the first frame hasn't completed yet.
  flutter_controller_->ForceRedraw();

  return true;
}

void FlutterWindow::OnDestroy() {
  if (downloads_) {
    downloads_->SetMethodCallHandler(nullptr);
    downloads_.reset();
  }
  if (flutter_controller_) {
    flutter_controller_ = nullptr;
  }

  Win32Window::OnDestroy();
}

LRESULT
FlutterWindow::MessageHandler(HWND hwnd, UINT const message,
                              WPARAM const wparam,
                              LPARAM const lparam) noexcept {
  // Give Flutter, including plugins, an opportunity to handle window messages.
  if (flutter_controller_) {
    std::optional<LRESULT> result =
        flutter_controller_->HandleTopLevelWindowProc(hwnd, message, wparam,
                                                      lparam);
    if (result) {
      return *result;
    }
  }

  switch (message) {
    case WM_FONTCHANGE:
      flutter_controller_->engine()->ReloadSystemFonts();
      break;
  }

  return Win32Window::MessageHandler(hwnd, message, wparam, lparam);
}
