-- +up
CREATE TABLE carriers (
    code text PRIMARY KEY,
    name varchar(120) NOT NULL
);

-- +down
DROP TABLE carriers;
