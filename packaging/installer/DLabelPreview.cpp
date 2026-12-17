#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <shobjidl.h>
#include <thumbcache.h>
#include <wincodec.h>
#include <wrl/client.h>
#include <wincrypt.h>
#include <xmllite.h>
#include <algorithm>
#include <new>
#include <vector>

using Microsoft::WRL::ComPtr;

namespace {
// These IDs must match the registrations in LabelPrintStudio.iss.
constexpr GUID ThumbnailId{0xd29075e9, 0x6961, 0x4971, {0x8b, 0x86, 0x96, 0xe8, 0x7a, 0xb5, 0xad, 0x2f}};
constexpr GUID PreviewId{0x8b59886d, 0x8951, 0x4731, {0x9c, 0x52, 0x8a, 0xca, 0xcf, 0x85, 0xbb, 0x35}};
constexpr wchar_t WindowClass[] = L"LabelPrintStudio.DLabelPreview";
constexpr ULONG MaxFile = 16 * 1024 * 1024;
constexpr DWORD MaxPng = 2 * 1024 * 1024;
constexpr UINT MaxSide = 4096;
HINSTANCE module;
long objects;

HRESULT ReadImage(IStream* input, UINT maxSide, HBITMAP* bitmap) {
    STATSTG info{};
    HRESULT hr = input->Stat(&info, STATFLAG_NONAME);
    if (FAILED(hr)) return hr;
    if (!info.cbSize.QuadPart || info.cbSize.QuadPart > MaxFile) return E_FAIL;
    hr = input->Seek({}, STREAM_SEEK_SET, nullptr);
    if (FAILED(hr)) return hr;

    ComPtr<IXmlReader> reader;
    hr = CreateXmlReader(__uuidof(IXmlReader), &reader, nullptr);
    if (FAILED(hr)) return hr;
    hr = reader->SetProperty(XmlReaderProperty_DtdProcessing, DtdProcessing_Prohibit);
    if (FAILED(hr)) return hr;
    hr = reader->SetInput(input);
    if (FAILED(hr)) return hr;
    XmlNodeType node;
    while ((hr = reader->Read(&node)) == S_OK && node != XmlNodeType_Element) {}
    if (hr != S_OK) return E_FAIL;
    const wchar_t* name;
    const wchar_t* ns;
    if (FAILED(reader->GetLocalName(&name, nullptr)) || wcscmp(name, L"DLabel") ||
        FAILED(reader->GetNamespaceUri(&ns, nullptr)) || *ns ||
        reader->MoveToAttributeByName(L"previewimage", nullptr) != S_OK) return E_FAIL;

    const wchar_t* encoded;
    UINT length;
    hr = reader->GetValue(&encoded, &length);
    if (FAILED(hr)) return hr;
    if (!length || length > 4 * ((MaxPng + 2) / 3) + 64 * 1024) return E_FAIL;
    DWORD bytes = 0;
    constexpr DWORD flags = CRYPT_STRING_BASE64 | CRYPT_STRING_STRICT;
    if (!CryptStringToBinaryW(encoded, length, flags, nullptr, &bytes, nullptr, nullptr) ||
        bytes < 33 || bytes > MaxPng) return E_FAIL;
    std::vector<BYTE> png(bytes);
    const BYTE signature[] = {0x89, 'P', 'N', 'G', 13, 10, 26, 10};
    if (!CryptStringToBinaryW(encoded, length, flags, png.data(), &bytes, nullptr, nullptr) ||
        !std::equal(std::begin(signature), std::end(signature), png.begin())) return E_FAIL;

    ComPtr<IWICImagingFactory> factory;
    hr = CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&factory));
    if (FAILED(hr)) return hr;
    ComPtr<IWICStream> imageStream;
    hr = factory->CreateStream(&imageStream);
    if (FAILED(hr)) return hr;
    hr = imageStream->InitializeFromMemory(png.data(), bytes);
    if (FAILED(hr)) return hr;
    ComPtr<IWICBitmapDecoder> decoder;
    hr = CoCreateInstance(CLSID_WICPngDecoder, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&decoder));
    if (FAILED(hr)) return hr;
    hr = decoder->Initialize(imageStream.Get(), WICDecodeMetadataCacheOnDemand);
    if (FAILED(hr)) return hr;
    ComPtr<IWICBitmapFrameDecode> frame;
    hr = decoder->GetFrame(0, &frame);
    if (FAILED(hr)) return hr;
    UINT width, height;
    hr = frame->GetSize(&width, &height);
    if (FAILED(hr)) return hr;
    if (!width || !height || width > MaxSide || height > MaxSide) return E_FAIL;

    ComPtr<IWICFormatConverter> converted;
    hr = factory->CreateFormatConverter(&converted);
    if (FAILED(hr)) return hr;
    hr = converted->Initialize(frame.Get(), GUID_WICPixelFormat32bppPBGRA, WICBitmapDitherTypeNone,
                               nullptr, 0, WICBitmapPaletteTypeCustom);
    if (FAILED(hr)) return hr;
    ComPtr<IWICBitmapSource> source = converted;
    UINT larger = std::max(width, height);
    if (larger > maxSide) {
        width = std::max(1u, width * maxSide / larger);
        height = std::max(1u, height * maxSide / larger);
        ComPtr<IWICBitmapScaler> scaler;
        hr = factory->CreateBitmapScaler(&scaler);
        if (FAILED(hr)) return hr;
        hr = scaler->Initialize(source.Get(), width, height, WICBitmapInterpolationModeFant);
        if (FAILED(hr)) return hr;
        source = scaler;
    }

    BITMAPINFO dib{};
    dib.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    dib.bmiHeader.biWidth = width;
    dib.bmiHeader.biHeight = -static_cast<LONG>(height);
    dib.bmiHeader.biPlanes = 1;
    dib.bmiHeader.biBitCount = 32;
    void* pixels;
    HBITMAP result = CreateDIBSection(nullptr, &dib, DIB_RGB_COLORS, &pixels, nullptr, 0);
    if (!result) return E_OUTOFMEMORY;
    hr = source->CopyPixels(nullptr, width * 4, width * height * 4, static_cast<BYTE*>(pixels));
    if (FAILED(hr)) DeleteObject(result);
    else *bitmap = result;
    return hr;
}

class Handler final : public IInitializeWithStream, public IThumbnailProvider, public IPreviewHandler {
public:
    explicit Handler(bool preview) : preview_(preview) { InterlockedIncrement(&objects); }
    ~Handler() { Unload(); InterlockedDecrement(&objects); }

    IFACEMETHODIMP QueryInterface(REFIID iid, void** out) override {
        if (!out) return E_POINTER;
        *out = nullptr;
        if (iid == IID_IUnknown || iid == __uuidof(IInitializeWithStream))
            *out = static_cast<IInitializeWithStream*>(this);
        else if (preview_ && iid == __uuidof(IPreviewHandler))
            *out = static_cast<IPreviewHandler*>(this);
        else if (!preview_ && iid == __uuidof(IThumbnailProvider))
            *out = static_cast<IThumbnailProvider*>(this);
        if (!*out) return E_NOINTERFACE;
        AddRef();
        return S_OK;
    }
    IFACEMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&refs_); }
    IFACEMETHODIMP_(ULONG) Release() override {
        ULONG count = InterlockedDecrement(&refs_);
        if (!count) delete this;
        return count;
    }

    IFACEMETHODIMP Initialize(IStream* stream, DWORD) override {
        if (!stream) return E_POINTER;
        if (stream_) return HRESULT_FROM_WIN32(ERROR_ALREADY_INITIALIZED);
        stream_ = stream;
        return S_OK;
    }
    IFACEMETHODIMP GetThumbnail(UINT size, HBITMAP* output, WTS_ALPHATYPE* alpha) override {
        if (!output || !alpha) return E_POINTER;
        *output = nullptr;
        *alpha = WTSAT_UNKNOWN;
        if (!stream_ || !size) return E_UNEXPECTED;
        try {
            HRESULT hr = ReadImage(stream_.Get(), std::min(size, MaxSide), output);
            if (SUCCEEDED(hr)) *alpha = WTSAT_ARGB;
            return hr;
        } catch (const std::bad_alloc&) { return E_OUTOFMEMORY; }
    }

    IFACEMETHODIMP SetWindow(HWND parent, const RECT* rect) override {
        if (!rect) return E_POINTER;
        parent_ = parent;
        if (window_) SetParent(window_, parent_);
        return SetRect(rect);
    }
    IFACEMETHODIMP SetRect(const RECT* rect) override {
        if (!rect) return E_POINTER;
        rect_ = *rect;
        if (window_) MoveWindow(window_, rect_.left, rect_.top, Width(), Height(), TRUE);
        return S_OK;
    }
    IFACEMETHODIMP DoPreview() override {
        if (!stream_ || !parent_ || window_) return E_UNEXPECTED;
        WTS_ALPHATYPE alpha;
        HRESULT hr = GetThumbnail(1600, &bitmap_, &alpha);
        if (FAILED(hr)) return hr;
        WNDCLASSW wc{};
        wc.lpfnWndProc = WindowProc;
        wc.hInstance = module;
        wc.lpszClassName = WindowClass;
        wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
        if (RegisterClassW(&wc) || GetLastError() == ERROR_CLASS_ALREADY_EXISTS)
            window_ = CreateWindowExW(0, WindowClass, L"", WS_CHILD | WS_VISIBLE,
                                       rect_.left, rect_.top, Width(), Height(), parent_, nullptr, module, this);
        if (window_) return S_OK;
        DeleteObject(bitmap_);
        bitmap_ = nullptr;
        return E_FAIL;
    }
    IFACEMETHODIMP Unload() override {
        if (window_) DestroyWindow(window_);
        window_ = nullptr;
        if (bitmap_) DeleteObject(bitmap_);
        bitmap_ = nullptr;
        stream_.Reset();
        return S_OK;
    }
    IFACEMETHODIMP SetFocus() override {
        if (window_) ::SetFocus(window_);
        return S_OK;
    }
    IFACEMETHODIMP QueryFocus(HWND* focused) override {
        if (!focused) return E_POINTER;
        *focused = GetFocus();
        return S_OK;
    }
    IFACEMETHODIMP TranslateAccelerator(MSG*) override { return S_FALSE; }

private:
    LONG Width() const { return std::max(0L, rect_.right - rect_.left); }
    LONG Height() const { return std::max(0L, rect_.bottom - rect_.top); }
    static LRESULT CALLBACK WindowProc(HWND window, UINT msg, WPARAM wp, LPARAM lp) {
        if (msg == WM_NCCREATE) {
            auto create = reinterpret_cast<CREATESTRUCTW*>(lp);
            SetWindowLongPtrW(window, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(create->lpCreateParams));
        } else if (msg == WM_PAINT) {
            auto handler = reinterpret_cast<Handler*>(GetWindowLongPtrW(window, GWLP_USERDATA));
            PAINTSTRUCT paint{};
            HDC dc = BeginPaint(window, &paint);
            RECT area;
            GetClientRect(window, &area);
            FillRect(dc, &area, GetSysColorBrush(COLOR_WINDOW));
            if (handler && handler->bitmap_ && area.right > 0 && area.bottom > 0)
                handler->Paint(dc, area.right, area.bottom);
            EndPaint(window, &paint);
            return 0;
        } else if (msg == WM_NCDESTROY) {
            auto handler = reinterpret_cast<Handler*>(GetWindowLongPtrW(window, GWLP_USERDATA));
            if (handler) handler->window_ = nullptr;
        }
        return DefWindowProcW(window, msg, wp, lp);
    }
    void Paint(HDC dc, int paneWidth, int paneHeight) const {
        BITMAP image{};
        if (!GetObjectW(bitmap_, sizeof(image), &image)) return;
        const double scale = std::min({1.0, double(paneWidth) / image.bmWidth, double(paneHeight) / image.bmHeight});
        const int width = std::max(1, static_cast<int>(image.bmWidth * scale));
        const int height = std::max(1, static_cast<int>(image.bmHeight * scale));
        HDC src = CreateCompatibleDC(dc);
        if (!src) return;
        HGDIOBJ previous = SelectObject(src, bitmap_);
        AlphaBlend(dc, (paneWidth - width) / 2, (paneHeight - height) / 2, width, height,
                   src, 0, 0, image.bmWidth, image.bmHeight, {AC_SRC_OVER, 0, 255, AC_SRC_ALPHA});
        SelectObject(src, previous);
        DeleteDC(src);
    }

    long refs_ = 1;
    bool preview_;
    ComPtr<IStream> stream_;
    HWND parent_ = nullptr;
    HWND window_ = nullptr;
    RECT rect_{};
    HBITMAP bitmap_ = nullptr;
};

class Factory final : public IClassFactory {
public:
    explicit Factory(bool preview) : preview_(preview) { InterlockedIncrement(&objects); }
    ~Factory() { InterlockedDecrement(&objects); }
    IFACEMETHODIMP QueryInterface(REFIID iid, void** out) override {
        if (!out) return E_POINTER;
        *out = nullptr;
        if (iid != IID_IUnknown && iid != IID_IClassFactory) return E_NOINTERFACE;
        *out = static_cast<IClassFactory*>(this);
        AddRef();
        return S_OK;
    }
    IFACEMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&refs_); }
    IFACEMETHODIMP_(ULONG) Release() override {
        ULONG count = InterlockedDecrement(&refs_);
        if (!count) delete this;
        return count;
    }
    IFACEMETHODIMP CreateInstance(IUnknown* outer, REFIID iid, void** out) override {
        if (!out) return E_POINTER;
        *out = nullptr;
        if (outer) return CLASS_E_NOAGGREGATION;
        auto handler = new (std::nothrow) Handler(preview_);
        if (!handler) return E_OUTOFMEMORY;
        HRESULT hr = handler->QueryInterface(iid, out);
        handler->Release();
        return hr;
    }
    IFACEMETHODIMP LockServer(BOOL lock) override {
        if (lock) InterlockedIncrement(&objects);
        else InterlockedDecrement(&objects);
        return S_OK;
    }
private:
    long refs_ = 1;
    bool preview_;
};
}  // namespace

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) module = instance;
    return TRUE;
}

STDAPI DllGetClassObject(REFCLSID id, REFIID iid, void** out) {
    if (!out) return E_POINTER;
    *out = nullptr;
    if (id != ThumbnailId && id != PreviewId) return CLASS_E_CLASSNOTAVAILABLE;
    auto factory = new (std::nothrow) Factory(id == PreviewId);
    if (!factory) return E_OUTOFMEMORY;
    HRESULT hr = factory->QueryInterface(iid, out);
    factory->Release();
    return hr;
}

STDAPI DllCanUnloadNow() {
    if (InterlockedCompareExchange(&objects, 0, 0)) return S_FALSE;
    UnregisterClassW(WindowClass, module);
    return S_OK;
}
