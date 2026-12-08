package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"
)

// NewRouter wires every route of the API.
func NewRouter(h *Handler) http.Handler {
	r := chi.NewRouter()
	r.Get("/parcels/{id}", h.GetParcel)
	r.Get("/carriers", h.ListCarriers)
	return r
}
