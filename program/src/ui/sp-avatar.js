/* sp-avatar.js —— 当前角色头像：选中 → 选图 → 裁剪 → 上传
 *
 * 头像存 characters/<当前角色>/avatar.png（角色包导出时一并带走）。
 * 点一次头像只是“选中”（黄框）；再点一次才弹系统选图，选完后在方形裁剪框里
 * 拖动 / 滚轮 / 滑条调整，点 ✓ 上传。没有头像时后端会先用一张立绘兜底。
 */
(function () {
  var WA2 = window.WA2 = window.WA2 || {};
  var $ = function (id) { return document.getElementById(id); };

  var avatar, img, fallback, picker;
  var selected = false;
  var crop = null;                 // { img, url, fit, zoom, scale, x, y, dragging, ... }
  var modal = null;
  var STAGE = 240;
  var OUT = 256;

  function flash(msg) {
    try { if (window.flash) window.flash(msg); } catch (e) {}
  }

  function refreshAvatar() {
    if (!avatar || !img) return;
    selected = false;
    avatar.classList.remove("sel");
    var url = "/api/character/avatar?t=" + Date.now();
    img.onload = function () { avatar.classList.add("hasimg"); };
    img.onerror = function () {
      avatar.classList.remove("hasimg");
      img.removeAttribute("src");
    };
    img.src = url;
  }

  function ensurePicker() {
    if (picker) return picker;
    picker = document.createElement("input");
    picker.type = "file";
    picker.accept = "image/*,.png,.jpg,.jpeg,.webp,.bmp,.gif";
    picker.setAttribute("data-no-uitext", "1");
    picker.style.cssText = "position:fixed;left:-9999px;top:0;width:1px;height:1px;opacity:0";
    picker.addEventListener("change", function () {
      var f = picker.files && picker.files[0];
      try { picker.value = ""; } catch (e) {}
      if (f) startCrop(f);
    });
    document.body.appendChild(picker);
    return picker;
  }

  function openPicker() {
    var p = ensurePicker();
    try { p.click(); } catch (e) {}
  }

  /* ---------------- 裁剪框 ---------------- */
  function ensureModal() {
    if (modal) return modal;
    modal = document.createElement("div");
    modal.id = "spAvatarCrop";
    modal.setAttribute("data-no-uitext", "1");
    modal.innerHTML =
      '<div class="spacWrap">' +
        '<div class="spacTitle">裁切角色头像</div>' +
        '<div class="spacStage" id="spacStage"><img id="spacImg" alt=""></div>' +
        '<div class="spacTools"><span>缩放</span>' +
          '<input type="range" id="spacZoom" min="1" max="3" step="0.01" value="1">' +
        '</div>' +
        '<div class="spacActions">' +
          '<button type="button" id="spacCancel" title="取消">×</button>' +
          '<button type="button" id="spacOk" title="完成">✓</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(modal);

    var stage = modal.querySelector("#spacStage");
    var zoom = modal.querySelector("#spacZoom");
    var imgEl = modal.querySelector("#spacImg");

    stage.addEventListener("pointerdown", function (e) {
      if (!crop) return;
      e.preventDefault();
      crop.dragging = true;
      crop.sx = e.clientX;
      crop.sy = e.clientY;
      crop.ox = crop.x;
      crop.oy = crop.y;
      stage.classList.add("dragging");
      try { stage.setPointerCapture(e.pointerId); } catch (err) {}
    });
    stage.addEventListener("pointermove", function (e) {
      if (!crop || !crop.dragging) return;
      crop.x = crop.ox + (e.clientX - crop.sx);
      crop.y = crop.oy + (e.clientY - crop.sy);
      clamp(); apply();
    });
    function endDrag() {
      if (!crop) return;
      crop.dragging = false;
      stage.classList.remove("dragging");
    }
    stage.addEventListener("pointerup", endDrag);
    stage.addEventListener("pointercancel", endDrag);
    stage.addEventListener("lostpointercapture", endDrag);
    stage.addEventListener("wheel", function (e) {
      if (!crop) return;
      e.preventDefault();
      var old = crop.zoom;
      var nz = Math.max(1, Math.min(3, old - e.deltaY * 0.0015));
      if (nz === old) return;
      zoom.value = String(nz);
      zoomTo(nz);
    }, { passive: false });
    zoom.addEventListener("input", function () { zoomTo(parseFloat(zoom.value) || 1); });

    modal.querySelector("#spacCancel").addEventListener("click", closeCrop);
    modal.querySelector("#spacOk").addEventListener("click", confirmCrop);
    modal.addEventListener("click", function (e) { if (e.target === modal) closeCrop(); });
    return modal;
  }

  function zoomTo(nz) {
    if (!crop) return;
    var oldScale = crop.scale;
    var cx = STAGE / 2, cy = STAGE / 2;
    // 以舞台中心为缩放中心，避免一放大就跑偏
    var ix = (cx - crop.x) / oldScale;
    var iy = (cy - crop.y) / oldScale;
    crop.zoom = nz;
    crop.scale = crop.fit * nz;
    crop.x = cx - ix * crop.scale;
    crop.y = cy - iy * crop.scale;
    clamp(); apply();
  }

  function clamp() {
    if (!crop || !crop.img) return;
    var w = crop.img.naturalWidth * crop.scale;
    var h = crop.img.naturalHeight * crop.scale;
    if (w <= STAGE) crop.x = (STAGE - w) / 2;
    else crop.x = Math.min(0, Math.max(STAGE - w, crop.x));
    if (h <= STAGE) crop.y = (STAGE - h) / 2;
    else crop.y = Math.min(0, Math.max(STAGE - h, crop.y));
  }

  function apply() {
    if (!crop || !crop.el) return;
    crop.el.style.transform = "translate(" + crop.x.toFixed(2) + "px," + crop.y.toFixed(2) + "px) scale(" + crop.scale.toFixed(5) + ")";
  }

  function startCrop(file) {
    var url = "";
    try { url = URL.createObjectURL(file); } catch (e) { flash("读不到图片"); return; }
    var im = new Image();
    im.onload = function () {
      if (!im.naturalWidth || !im.naturalHeight) { URL.revokeObjectURL(url); flash("图片无效"); return; }
      ensureModal();
      var el = modal.querySelector("#spacImg");
      el.src = url;
      el.style.width = im.naturalWidth + "px";
      el.style.height = im.naturalHeight + "px";
      crop = {
        img: im, el: el, url: url,
        fit: Math.max(STAGE / im.naturalWidth, STAGE / im.naturalHeight),
        zoom: 1, scale: 0, x: 0, y: 0, dragging: false
      };
      crop.scale = crop.fit;
      crop.x = (STAGE - im.naturalWidth * crop.scale) / 2;
      crop.y = (STAGE - im.naturalHeight * crop.scale) / 2;
      clamp(); apply();
      var z = modal.querySelector("#spacZoom");
      z.value = "1";
      modal.classList.add("show");
      modal.setAttribute("aria-hidden", "false");
    };
    im.onerror = function () { URL.revokeObjectURL(url); flash("图片读取失败"); };
    im.src = url;
  }

  function closeCrop() {
    if (crop && crop.url) { try { URL.revokeObjectURL(crop.url); } catch (e) {} }
    crop = null;
    if (modal) {
      modal.classList.remove("show");
      modal.setAttribute("aria-hidden", "true");
      var el = modal.querySelector("#spacImg");
      if (el) el.removeAttribute("src");
    }
    selected = false;
    if (avatar) avatar.classList.remove("sel");
  }

  function confirmCrop() {
    if (!crop) return;
    var c = crop, im = c.img, sc = c.scale;
    var sx = -c.x / sc, sy = -c.y / sc, sw = STAGE / sc, sh = STAGE / sc;
    var cv = document.createElement("canvas");
    cv.width = OUT; cv.height = OUT;
    var ctx = cv.getContext("2d");
    try {
      ctx.drawImage(im, sx, sy, sw, sh, 0, 0, OUT, OUT);
    } catch (e) { flash("裁剪失败"); return; }
    cv.toBlob(function (blob) {
      if (!blob) { flash("裁剪失败"); return; }
      flash("正在保存头像…");
      fetch("/api/character/avatar", {
        method: "POST",
        headers: { "Content-Type": "image/png" },
        body: blob
      }).then(function (r) { return r.json(); })
        .then(function (d) {
          if (d && d.ok) {
            closeCrop();
            refreshAvatar();
            flash("头像已保存");
          } else {
            flash((d && d.error) || "头像保存失败");
          }
        })
        .catch(function () { flash("头像保存失败"); });
    }, "image/png");
  }

  function toggleSelect() {
    if (!avatar) return;
    if (crop) return;
    if (!selected) {
      selected = true;
      avatar.classList.add("sel");
      return;
    }
    selected = false;
    avatar.classList.remove("sel");
    openPicker();
  }

  function bind() {
    avatar = $("spAvatar");
    img = $("spAvatarImg");
    fallback = $("spAvatarFallback");
    if (!avatar) return;
    avatar.addEventListener("click", function (e) {
      e.stopPropagation();
      toggleSelect();
    });
    avatar.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        e.stopPropagation();
        toggleSelect();
      }
    });
    document.addEventListener("click", function (e) {
      if (!selected) return;
      if (e.target === avatar || (avatar.contains && avatar.contains(e.target))) return;
      selected = false;
      avatar.classList.remove("sel");
    });
    window.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && crop) {
        e.preventDefault();
        e.stopPropagation();
        closeCrop();
      }
    }, true);
    refreshAvatar();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }

  var api = { refresh: refreshAvatar, toggleSelect: toggleSelect };
  WA2.spAvatar = api;
  window.__refreshAvatar = refreshAvatar;
  WA2.register && WA2.register("spAvatar", api);
})();
