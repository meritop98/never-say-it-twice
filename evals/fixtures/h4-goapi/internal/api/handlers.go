package api

import (
	"encoding/json"
	"net/http"

	"github.com/go-chi/chi/v5"

	"example.com/parceltrack/internal/store"
)

type Handler struct {
	Store *store.Store
}

func (h *Handler) GetParcel(w http.ResponseWriter, r *http.Request) {
	p, err := h.Store.GetParcel(r.Context(), chi.URLParam(r, "id"))
	if err == store.ErrNotFound {
		http.Error(w, "not found", http.StatusNotFound)
		return
	}
	if err != nil {
		http.Error(w, "internal error", http.StatusInternalServerError)
		return
	}
	json.NewEncoder(w).Encode(p)
}

func (h *Handler) ListCarriers(w http.ResponseWriter, r *http.Request) {
	cs, err := h.Store.ListCarriers(r.Context())
	if err != nil {
		http.Error(w, "internal error", http.StatusInternalServerError)
		return
	}
	json.NewEncoder(w).Encode(cs)
}
