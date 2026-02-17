from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, DateTime, Float, Text, Date
from sqlalchemy.orm import relationship
from datetime import datetime
from .database import Base

class Branch(Base):
    __tablename__ = "branches"
    branch_id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True, index=True)
    location = Column(String)
    cars = relationship("Car", back_populates="branch")

class CarCategory(Base):
    __tablename__ = "car_categories"
    category_id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True) # e.g., Sedan, SUV, Luxury
    base_rate_per_day = Column(Float)
    cars = relationship("Car", back_populates="category")

class Car(Base):
    __tablename__ = "cars"
    car_id = Column(Integer, primary_key=True, index=True)
    make = Column(String)
    model = Column(String)
    year = Column(Integer)
    color = Column(String)
    license_plate = Column(String, unique=True)
    status = Column(String, default="Available") # Available, Rented, Maintenance
    branch_id = Column(Integer, ForeignKey("branches.branch_id"))
    category_id = Column(Integer, ForeignKey("car_categories.category_id"))

    branch = relationship("Branch", back_populates="cars")
    category = relationship("CarCategory", back_populates="cars")
    rentals = relationship("Rental", back_populates="car")
    maintenances = relationship("CarMaintenance", back_populates="car")

class Customer(Base):
    __tablename__ = "customers"
    customer_id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String)
    last_name = Column(String)
    email = Column(String, unique=True, index=True)
    phone = Column(String)
    driver_license = Column(String, unique=True)
    national_id = Column(String, unique=True, nullable=True)
    rentals = relationship("Rental", back_populates="customer")

class Rental(Base):
    __tablename__ = "rentals"
    rental_id = Column(Integer, primary_key=True, index=True)
    rental_date = Column(DateTime, default=datetime.utcnow)
    return_date = Column(DateTime, nullable=True)
    total_amount = Column(Float, nullable=True)
    status = Column(String, default="Active") # Active, Completed, Cancelled
    
    customer_id = Column(Integer, ForeignKey("customers.customer_id"))
    car_id = Column(Integer, ForeignKey("cars.car_id"))
    
    customer = relationship("Customer", back_populates="rentals")
    car = relationship("Car", back_populates="rentals")
    payment = relationship("Payment", back_populates="rental", uselist=False)

class Payment(Base):
    __tablename__ = "payments"
    payment_id = Column(Integer, primary_key=True, index=True)
    payment_date = Column(DateTime, default=datetime.utcnow)
    amount = Column(Float)
    method = Column(String) # Credit Card, Cash, etc.
    card_number = Column(String, nullable=True)
    card_expiry = Column(String, nullable=True)
    rental_id = Column(Integer, ForeignKey("rentals.rental_id"))

    rental = relationship("Rental", back_populates="payment")

class CarMaintenance(Base):
    __tablename__ = "car_maintenance"
    maintenance_id = Column(Integer, primary_key=True, index=True)
    description = Column(Text)
    maintenance_date = Column(Date)
    cost = Column(Float)
    car_id = Column(Integer, ForeignKey("cars.car_id"))
    
    car = relationship("Car", back_populates="maintenances")

class QueryCache(Base):
    __tablename__ = "query_cache"
    cache_id = Column(Integer, primary_key=True, index=True)
    question = Column(Text, unique=True, index=True)
    generated_sql = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

class ChatSession(Base):
    __tablename__ = "chat_sessions"
    session_id = Column(String, primary_key=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    messages = relationship("ChatMessage", back_populates="session", cascade="all, delete-orphan")

class ChatMessage(Base):
    __tablename__ = "chat_messages"
    message_id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("chat_sessions.session_id"))
    role = Column(String) # "user" or "assistant"
    content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    session = relationship("ChatSession", back_populates="messages")
