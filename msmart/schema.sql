CREATE TABLE IF NOT EXISTS products (
    id          INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    barcode     VARCHAR(32)   NOT NULL UNIQUE,
    name        VARCHAR(100)  NOT NULL,
    brand       VARCHAR(60)   NOT NULL DEFAULT '',
    unit_price  DECIMAL(10,2) NOT NULL,
    tax_rate    DECIMAL(5,2)  NOT NULL DEFAULT 0,
    stock       INT           NOT NULL DEFAULT 0,
    is_active   BOOLEAN       NOT NULL DEFAULT TRUE,
    CONSTRAINT chk_products_price CHECK (unit_price > 0),
    CONSTRAINT chk_products_tax   CHECK (tax_rate BETWEEN 0 AND 100),
    CONSTRAINT chk_products_stock CHECK (stock >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS bills (
    id             INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    customer_name  VARCHAR(100)  NOT NULL,
    created_at     DATETIME      NOT NULL,
    subtotal       DECIMAL(14,2) NOT NULL,
    tax_total      DECIMAL(14,2) NOT NULL,
    total          DECIMAL(14,2) NOT NULL,
    INDEX idx_bills_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Name, price and tax are copied at the time of sale, so later product
-- edits never change an old invoice.
CREATE TABLE IF NOT EXISTS bill_items (
    id             INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    bill_id        INT UNSIGNED  NOT NULL,
    product_id     INT UNSIGNED  NOT NULL,
    product_name   VARCHAR(100)  NOT NULL,
    quantity       INT           NOT NULL,
    unit_price     DECIMAL(10,2) NOT NULL,
    tax_rate       DECIMAL(5,2)  NOT NULL,
    line_subtotal  DECIMAL(14,2) NOT NULL,
    line_tax       DECIMAL(14,2) NOT NULL,
    line_total     DECIMAL(14,2) NOT NULL,
    UNIQUE KEY uq_bill_product (bill_id, product_id),
    CONSTRAINT fk_items_bill    FOREIGN KEY (bill_id)    REFERENCES bills (id) ON DELETE CASCADE,
    CONSTRAINT fk_items_product FOREIGN KEY (product_id) REFERENCES products (id),
    CONSTRAINT chk_items_quantity CHECK (quantity > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
