/**
 * OrderAudit PWA: service worker registration + offline outbox.
 * Orders captured offline go to IndexedDB with a client_uuid; synced
 * to /sales/api/sync-order/ on the online event or via the Retry button.
 */

(function () {
  'use strict';

  const DB_NAME = 'orderaudit-outbox';
  const STORE = 'pending-orders';
  const CACHE_NAME = 'orderaudit-v1';

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/pwa/sw.js', { scope: '/' }).catch(function () {});
  }

  // Cache the current page so it is available offline (after login).
  function cacheCurrentPage() {
    if (!('caches' in window)) return Promise.resolve();
    var path = window.location.pathname;
    if (path === '/accounts/login/' || path === '/accounts/logout/') return Promise.resolve();
    return caches.open(CACHE_NAME).then(function (cache) {
      return fetch(path, { credentials: 'same-origin' }).then(function (res) {
        if (res.ok) cache.put(path, res.clone());
      }).catch(function () {});
    });
  }

  // Clear all caches and the outbox (called on logout so one user's
  // pages are never served to another).
  function clearAll() {
    var jobs = [];
    if ('caches' in window) {
      jobs.push(caches.keys().then(function (keys) {
        return Promise.all(keys.map(function (k) { return caches.delete(k); }));
      }));
    }
    jobs.push(openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE, 'readwrite');
        tx.objectStore(STORE).clear();
        tx.oncomplete = function () { db.close(); resolve(); };
        tx.onerror = function () { db.close(); reject(tx.error); };
      });
    }));
    return Promise.all(jobs);
  }

  // ---------- IndexedDB helpers ----------
  function openDb() {
    return new Promise(function (resolve, reject) {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = function (e) {
        const db = e.target.result;
        if (!db.objectStoreNames.contains(STORE)) {
          db.createObjectStore(STORE, { keyPath: 'client_uuid' });
        }
      };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error); };
    });
  }

  function dbPut(order) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        const tx = db.transaction(STORE, 'readwrite');
        tx.objectStore(STORE).put(order);
        tx.oncomplete = function () { db.close(); resolve(); };
        tx.onerror = function () { db.close(); reject(tx.error); };
      });
    });
  }

  function dbDelete(uuid) {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        const tx = db.transaction(STORE, 'readwrite');
        tx.objectStore(STORE).delete(uuid);
        tx.oncomplete = function () { db.close(); resolve(); };
        tx.onerror = function () { db.close(); reject(tx.error); };
      });
    });
  }

  function dbGetAll() {
    return openDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        const tx = db.transaction(STORE, 'readonly');
        const req = tx.objectStore(STORE).getAll();
        req.onsuccess = function () { db.close(); resolve(req.result || []); };
        req.onerror = function () { db.close(); reject(req.error); };
      });
    });
  }

  // ---------- Outbox sync ----------
  function getCsrf() {
    const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (input) return input.value;
    const m = document.cookie.match(/csrftoken=([^;]+)/);
    return m ? m[1] : '';
  }

  function syncOne(order) {
    return fetch('/sales/api/sync-order/', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrf(),
      },
      body: JSON.stringify(order),
    }).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return res.json();
    }).then(function (data) {
      if (data.ok) {
        return dbDelete(order.client_uuid);
      }
      throw new Error(data.error || 'sync failed');
    });
  }

  function syncAll() {
    return dbGetAll().then(function (orders) {
      return orders.reduce(function (chain, order) {
        return chain.then(function () { return syncOne(order); });
      }, Promise.resolve());
    });
  }

  function updateBadge() {
    const badge = document.getElementById('offline-badge');
    const countEl = document.getElementById('pending-count');
    if (!badge) return;
    dbGetAll().then(function (orders) {
      if (orders.length > 0) {
        badge.hidden = false;
        if (countEl) countEl.textContent = orders.length;
      } else {
        badge.hidden = true;
      }
    });
  }

  // Expose for page scripts
  window.orderAuditOutbox = {
    put: dbPut,
    getAll: dbGetAll,
    syncAll: function () {
      return syncAll().then(updateBadge);
    },
    refreshBadge: updateBadge,
    cacheCurrentPage: cacheCurrentPage,
    clearAll: clearAll,
  };

  // ---------- Event wiring ----------
  window.addEventListener('online', function () {
    syncAll().then(updateBadge);
  });

  document.addEventListener('DOMContentLoaded', function () {
    updateBadge();
    cacheCurrentPage();
  });
})();
