package main

import (
	"log"
	"net/http"
	"os"

	"example.com/parceltrack/internal/api"
	"example.com/parceltrack/internal/store"
)

func main() {
	st, err := store.Open(os.Getenv("DATABASE_URL"))
	if err != nil {
		log.Fatal(err)
	}
	h := &api.Handler{Store: st}
	log.Fatal(http.ListenAndServe(":8080", api.NewRouter(h)))
}
