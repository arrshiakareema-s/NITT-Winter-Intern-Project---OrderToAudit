/**
 * OrderAudit PWA: service worker registration + offline outbox.
 * Orders captured offline go to IndexedDB with a client_uuid; synced
 * to /sales/api/sync-order/ on the online event or via the Retry button.
 */

(function () {
  'use strict';

  const DB_NAME = 'orderaudit-outbox';
  const STORE = 'pending-orders';

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/pwa/sw.js').catch(function () {});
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
  };

  // ---------- Event wiring ----------
  window.addEventListener('online', function () {
    syncAll().then(updateBadge);
  });

  document.addEventListener('DOMContentLoaded', updateBadge);
})();
