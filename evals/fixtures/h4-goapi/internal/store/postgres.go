package store

import (
	"context"
	"database/sql"
	"errors"
)

var ErrNotFound = errors.New("not found")

type Parcel struct {
	ID      string `json:"id"`
	Carrier string `json:"carrier"`
	Status  string `json:"status"`
}

type Carrier struct {
	Code string `json:"code"`
	Name string `json:"name"`
}

type Store struct {
	db *sql.DB
}

func Open(url string) (*Store, error) {
	db, err := sql.Open("postgres", url)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(10)
	return &Store{db: db}, nil
}

func (s *Store) GetParcel(ctx context.Context, id string) (*Parcel, error) {
	row := s.db.QueryRowContext(ctx,
		`SELECT id, carrier_code, status FROM parcels WHERE id = $1`, id)
	var p Parcel
	if err := row.Scan(&p.ID, &p.Carrier, &p.Status); err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, err
	}
	return &p, nil
}

func (s *Store) ListCarriers(ctx context.Context) ([]Carrier, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT code, name FROM carriers ORDER BY code`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Carrier
	for rows.Next() {
		var c Carrier
		if err := rows.Scan(&c.Code, &c.Name); err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	return out, rows.Err()
}
